"""Native patient registration, scoped duplicates, explicit edits and receipts."""
import json
import re
import frappe
from frappe.utils import getdate
from rehab import charge_access as A
from rehab.patient_registration_rules import FIELDS, SENSITIVE, TYPES, SOURCES, identity_number, phone_key, masked, age
from rehab.patient_registration_guard import registration
from rehab.assessment_rules import digest
from rehab.scheduling_writes import atomic_task_action, controlled_write

PATIENT="Patient"
OP="Rehab Patient Operation"
PREFIX="patient_registration_"
LABELS=dict(first_name="姓名／名",middle_name="中间名",last_name="姓氏",sex="性别",dob="出生日期",uid="证件号码",mobile="手机号",phone="联系电话",email="电子邮箱",rehab_id_type="证件类型",rehab_id_country="证件签发国家或地区",rehab_contact_name="联系人姓名",rehab_contact_relation="联系人关系",rehab_contact_phone="联系人电话",rehab_registration_address="登记住址",rehab_registration_source="登记来源",rehab_registration_note="登记备注")


def fields(right="read"):
    meta=frappe.get_meta(PATIENT);levels=set(meta.get_permlevel_access(right))
    return [k for k in FIELDS if meta.get_field(k) and meta.get_field(k).permlevel in levels and (right=="read" or not meta.get_field(k).read_only)]


def creation_fields():
    # A create-only physician may fill ordinary registration fields. Higher
    # permission levels still require an explicit field write grant.
    allowed = set(fields("write"))
    meta = frappe.get_meta(PATIENT)
    fields_for_create = set(fields("create"))
    return [k for k in FIELDS if k in allowed or
            (k in fields_for_create and not meta.get_field(k).permlevel)]


def access():
    from rehab.console_menu import INTAKE_PROFILES, require_workstation

    require_workstation(INTAKE_PROFILES[0])
    A.require(PATIENT,"read")
    if "patient_name" not in A.fields(PATIENT,("patient_name",)):
        A.fail("缺少患者姓名读取权限。",frappe.PermissionError)


def checked(name,right="read",lock=False):
    access();return A.checked(PATIENT,name,right,lock)


def reveal_fields(doc):
    if frappe.session.user == "Administrator":return [k for k in SENSITIVE if k in fields()]
    meta=frappe.get_meta(PATIENT);roles=A.roles()
    levels={p.permlevel for p in meta.permissions if p.role in roles and p.get("mask") and (not p.if_owner or doc.owner==frappe.session.user)}
    return [k for k in SENSITIVE if k in fields() and meta.get_field(k).permlevel in levels]


def can_reveal(doc):
    # Mask is a native field-level permission, not a document action ptype.
    return bool(reveal_fields(doc))


def public(doc):
    readable=set(fields());value={k:doc.get(k) for k in FIELDS if k in readable}
    for key in SENSITIVE:
        if key in value:value[key]=masked(value[key],key)
    if value.get("dob"):value["dob"]=str(value["dob"])
    value.update(name=doc.name,patient_name=doc.patient_name,modified=str(doc.modified),creation=str(doc.creation),status=doc.status,
                 age=age(doc.dob,str(getdate())) if "dob" in readable else None,can_edit=A.can(PATIENT,"write",doc) and bool(fields("write")),can_reveal=can_reveal(doc),
                 identity_state=("已登记，待核实" if doc.uid else "未提供证件") if "uid" in readable else None)
    return value


def options_for(dt,label="name"):
    if not A.can(dt,"read"):return []
    return [dict(value=r.name,label=frappe._(r.get(label) or r.name)) for r in A.query(dt,fields=list(set(("name",label))),order_by=label,limit=None)]


@frappe.whitelist(allow_guest=True,methods=["GET"])
def get_options():
    access();genders=options_for("Gender");countries=options_for("Country")
    from rehab.patient_visit_console import readable
    return A.no_store(dict(genders=genders,countries=countries,identity_types=list(TYPES),sources=list(SOURCES),site_today=str(getdate()),read_fields=fields(),write_fields=fields("write"),
                          create_fields=creation_fields(),can_create=A.can(PATIENT,"create") and {"first_name","sex"}.issubset(creation_fields()) and bool(genders),can_write=A.can(PATIENT,"write"),can_read_visits=any(readable(dt) for dt in ("Patient Encounter","Inpatient Record"))))


def native_matches(keyword):
    pattern=A.like(keyword);allowed=set(fields());terms=["name like %s","patient_name like %s"];args=[pattern,pattern]
    if "uid" in allowed:
        terms.append("uid=%s");args.append(identity_number(keyword))
    digits=phone_key(keyword)
    if digits and len(digits)>=5:
        for k in ("mobile","phone"):
            if k in allowed:terms.append("REGEXP_REPLACE(coalesce("+k+",''),'[^0-9]','')=%s");args.append(digits)
    return frappe.db.sql("select name from tabPatient where "+" or ".join(terms),tuple(args),pluck=True)


@frappe.whitelist(allow_guest=True,methods=["GET"])
def get_patients(keyword="",status="",current=1,page_size=20):
    access();filters={};keyword=A.text(keyword,120,empty=True)
    if status:
        if status not in ("Active","Disabled"):A.fail("档案状态无效。")
        filters["status"]=status
    if keyword:filters["name"]=["in",native_matches(keyword)]
    rows=A.query(PATIENT,fields=["name"],filters=filters,limit=None,order_by="modified desc,name")
    size=A.integer(page_size);offset=(A.integer(current,1,100000)-1)*size
    data=[public(checked(r.name)) for r in rows[offset:offset+size]]
    return A.no_store(dict(data=data,total=len(rows),success=True))


def visits(doc):
    result=[]
    for dt,date_field,extra in (("Patient Encounter","encounter_date",("medical_department",)),("Inpatient Record","admitted_datetime",("medical_department","discharge_datetime"))):
        required=("patient","company",date_field,"status",*extra) if dt=="Inpatient Record" else ("patient","company",date_field,*extra)
        if dt=="Patient Encounter":required+= ("inpatient_record","emergency_record")
        if not A.can(dt,"read") or not set(required).issubset(A.fields(dt,required)):continue
        filters={"patient":doc.name}
        if dt=="Patient Encounter":filters.update(inpatient_record=["is","not set"],emergency_record=["is","not set"])
        for row in A.query(dt,fields=["name",*required],filters=filters,order_by=date_field+" desc",limit=50):
            source=A.checked(dt,row.name)
            if not A.can("Company","read") or not A.query("Company",fields=["name"],filters={"name":row.company},limit=1):continue
            if row.get("medical_department") and not A.query("Medical Department",fields=["name"],filters={"name":row.medical_department},limit=1):continue
            result.append(dict(name=row.name,kind=dt,company=row.company,department=row.get("medical_department"),date=str(row.get(date_field)),status=row.get("status")))
    return result


def history(doc):
    readable=set(fields());events=[]
    for entry in frappe.get_all(OP,filters={"patient":doc.name,"action":["like",PREFIX+"%"]},fields=["name","actor","creation","action","extra_json"],order_by="creation desc",limit_page_length=100):
        extra=json.loads(entry.extra_json or "{}");changes=[]
        for change in extra.get("changes",[]):
            if change["field"] in readable:changes.append(dict(change,label=LABELS.get(change["field"],change["field"])))
        events.append(dict(name=entry.name,actor=entry.actor,creation=str(entry.creation),action={"create":"患者建档","edit":"资料修改","reveal":"查看敏感资料"}.get(entry.action.removeprefix(PREFIX),"登记操作"),reason=extra.get("reason",""),changes=changes))
    return events


@frappe.whitelist(allow_guest=True,methods=["GET"])
def get_detail(name):
    doc=checked(name)
    return A.no_store(dict(row=public(doc),history=history(doc),visits=visits(doc),notice="就诊记录仅展示当前有权读取的门诊或住院来源，每类最多50条。建档不生成就诊、医嘱、预约或执行记录。"))


@frappe.whitelist(allow_guest=True,methods=["GET"])
def get_edit_context(name):
    doc=checked(name,"write");allowed=set(fields("write"));values={k:doc.get(k) for k in FIELDS if k in allowed and k not in SENSITIVE}
    if values.get("dob"):values["dob"]=str(values["dob"])
    return A.no_store(dict(row=public(doc),values=values,saved_sensitive={k:masked(doc.get(k),k) for k in SENSITIVE if k in fields()},write_fields=list(allowed)))


def clean(values,new=False):
    values=A.payload(values,FIELDS);allowed=set(creation_fields() if new else fields("write"))
    if set(values)-allowed:A.fail("提交包含未授权修改的患者字段。",frappe.PermissionError)
    result={}
    for key,value in values.items():
        if value in (None,""):result[key]=None;continue
        if key=="dob":
            try:
                if not isinstance(value,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",value):raise ValueError()
                value=str(getdate(value))
                if getdate(value)>getdate():raise ValueError()
            except (ValueError,TypeError,OverflowError):A.fail("出生日期须为不晚于今天的有效日期。")
        else:value=A.text(value,1000 if key in ("rehab_registration_address","rehab_registration_note") else 140)
        if key=="uid":
            value=identity_number(value)
            if "*" in value or "•" in value:A.fail("请填写实际证件号码，不能保存脱敏占位内容。")
        if key in ("mobile","phone","rehab_contact_phone") and not re.fullmatch(r"[+\d\s().\-]{5,40}",value):A.fail("联系电话格式无效。")
        if key=="email":
            from frappe.utils import validate_email_address
            if not validate_email_address(value):A.fail("电子邮箱格式无效。")
        if key=="rehab_id_type" and value not in TYPES:A.fail("证件类型无效。")
        if key=="rehab_registration_source" and value not in SOURCES:A.fail("登记来源无效。")
        if key in ("sex","rehab_id_country"):A.checked("Gender" if key=="sex" else "Country",value)
        result[key]=value
    if new and not all(result.get(k) for k in ("first_name","sex")):A.fail("请填写姓名并选择原生性别选项。")
    return result


def duplicates(doc):
    strong=[]
    if doc.uid:
        rows=frappe.db.sql("select name,uid from tabPatient where coalesce(uid,'')!='' and name!=%s",doc.name or "",as_dict=True)
        strong=[r.name for r in rows if identity_number(r.uid)==identity_number(doc.uid)]
    names=" ".join(str(doc.get(k) or "").strip() for k in ("first_name","middle_name","last_name") if doc.get(k))
    terms=["patient_name=%s"];args=[names]
    for key in ("mobile","phone"):
        if doc.get(key):terms.append("REGEXP_REPLACE(coalesce("+key+",''),'[^0-9]','')=%s");args.append(phone_key(doc.get(key)))
    soft=frappe.db.sql("select name from tabPatient where name!=%s and ("+" or ".join(terms)+")",(doc.name or "",*args),pluck=True)
    visible=[]
    if strong or soft:
        for row in A.query(PATIENT,fields=["name"],filters={"name":["in",list(set(strong+soft))]},limit=51):
            try:person=checked(row.name)
            except frappe.PermissionError:continue
            view=public(person);visible.append(dict(name=person.name,patient_name=person.patient_name,sex=view.get("sex"),dob=view.get("dob"),mobile=view.get("mobile"),match="证件一致" if person.name in strong else "姓名或电话相似"))
    return dict(blocked=bool(strong),has_possible_duplicates=bool(soft),candidates=visible[:50],notice="证件信息需要授权核实，不能重复建档。" if strong else "姓名或联系电话相似不代表同一患者；请核实后明确确认继续。" if soft else "当前未发现相同证件或相似姓名、电话；保存时会再次核验。"),digest(sorted(set(strong+soft)))


def prepare(data,lock=False):
    access();new=not data.get("name")
    if new:
        A.require(PATIENT,"create");doc=frappe.new_doc(PATIENT);doc.invite_user=0
    else:
        doc=checked(A.text(data["name"]),"write",lock);A.version(doc,data.get("modified"))
    before={k:doc.get(k) for k in FIELDS};values=clean(data.get("values",{}),new)
    for key,value in values.items():doc.set(key,value)
    if not doc.first_name or not doc.sex:A.fail("姓名和性别不能为空。")
    if not new and not any(str(before[k] or "")!=str(doc.get(k) or "") for k in values):A.fail("没有需要保存的资料变更。")
    doc.set_full_name()
    A.require(PATIENT,"create" if new else "write",doc)
    return doc,before,new


def receipt(doc,request_id,action,fingerprint,reason,changes):
    from rehab.patient_v7_models import controlled
    with controlled():
        frappe.get_doc(dict(doctype=OP,actor=frappe.session.user,request_id="registration:"+request_id,action=PREFIX+action,request_digest=fingerprint,patient=doc.name,target=doc.name,refs_json=json.dumps([dict(doctype=PATIENT,name=doc.name)]),receipt_json=json.dumps(dict(name=doc.name)),extra_json=json.dumps(dict(reason=reason,changes=changes),ensure_ascii=False,default=str))).insert(ignore_permissions=True)


def actor_lock():
    rows=frappe.db.sql("select enabled,user_type from tabUser where name=%s for update",frappe.session.user,as_dict=True)
    if not rows or not rows[0].enabled or rows[0].user_type!="System User":A.fail("当前账号不能办理患者登记。",frappe.PermissionError)


def billing_ready(doc):
    if not frappe.db.get_single_value("Healthcare Settings","link_customer_to_patient"):
        if doc.is_new():
            return "本站未开启自动关联收费客户。可以继续建档，请在收费前联系医院管理员关联客户，并核对医疗设置中的患者与客户关联选项。"
        return
    if doc.customer:return
    from frappe.utils.nestedset import get_root_of
    group=frappe.db.get_single_value("Selling Settings","customer_group") or frappe.db.exists("Customer Group","Individual")
    territory=frappe.db.get_single_value("Selling Settings","territory") or get_root_of("Territory")
    if not group or not territory:A.fail("请先由授权人员配置原生患者客户关联所需的默认客户组和区域。")


@frappe.whitelist(allow_guest=True,methods=["POST"])
@atomic_task_action
@controlled_write
def preview_save(data):
    data=A.payload(data,("name","modified","values","reason","request_id"));data["request_id"]=A.text(data.get("request_id"),80);data["reason"]=A.text(data.get("reason"),1000)
    doc,before,new=prepare(data);report,dupes=duplicates(doc)
    billing_notice = billing_ready(doc)
    changes=[dict(field=k,label=LABELS[k],before=masked(before[k],k) if k in SENSITIVE else str(before[k] or ""),after=masked(doc.get(k),k) if k in SENSITIVE else str(doc.get(k) or "")) for k in data["values"] if str(before[k] or "")!=str(doc.get(k) or "")]
    token=frappe.generate_hash(length=40)
    frappe.cache.set_value("rehab_registration:"+token,dict(user=frappe.session.user,sid=frappe.session.sid,intent=data,duplicates=dupes),expires_in_sec=300)
    return A.no_store(dict(token=token,**report,changes=changes,can_confirm=not report["blocked"],
                           billing_notice=billing_notice,action="患者建档" if new else "资料修改"))


@frappe.whitelist(allow_guest=True,methods=["POST"])
@atomic_task_action
@controlled_write
def confirm_save(data):
    data=A.payload(data,("token","duplicates_confirmed"));token=A.text(data.get("token"),40);cached=frappe.cache.get_value("rehab_registration:"+token)
    if not cached or (cached["user"],cached["sid"])!=(frappe.session.user,frappe.session.sid):A.fail("预览已失效，请重新核对。",frappe.PermissionError)
    actor_lock();intent=cached["intent"];fingerprint=digest(intent);key="registration:"+intent["request_id"]
    previous=frappe.db.get_value(OP,dict(actor=frappe.session.user,request_id=key),["patient","request_digest"],as_dict=True,for_update=True)
    if previous:
        if previous.request_digest!=fingerprint:A.fail("请求编号已用于其他登记内容。")
        return A.no_store(dict(name=checked(previous.patient).name,replayed=True))
    doc,before,new=prepare(intent,lock=True);report,dupes=duplicates(doc)
    if report["blocked"]:A.fail("证件信息需由授权人员核实，请勿重复建档。")
    if dupes!=cached["duplicates"]:A.fail("候选档案已变化，请重新预览核对。")
    if report["has_possible_duplicates"] and data.get("duplicates_confirmed") is not True:A.fail("请核实可能重复的档案并明确确认。")
    billing_ready(doc)
    with registration(doc):
        try:
            doc.insert(ignore_permissions=True) if new else doc.save(ignore_permissions=True)
        except (frappe.DuplicateEntryError,frappe.UniqueValidationError):A.fail("登记信息存在冲突，请重新查重核实。")
    checked(doc.name)
    changes=[dict(field=k,before=masked(before[k],k) if k in SENSITIVE else str(before[k] or ""),after=masked(doc.get(k),k) if k in SENSITIVE else str(doc.get(k) or "")) for k in intent["values"] if str(before[k] or "")!=str(doc.get(k) or "")]
    receipt(doc,intent["request_id"],"create" if new else "edit",fingerprint,intent["reason"],changes)
    A.audit(doc,"患者建档" if new else "登记资料修改",intent["reason"])
    return A.no_store(dict(name=doc.name,replayed=False))


@frappe.whitelist(allow_guest=True,methods=["GET"])
def get_receipt(request_id):
    access();key="registration:"+A.text(request_id,80)
    name=frappe.db.get_value(OP,dict(actor=frappe.session.user,request_id=key),"patient")
    return A.no_store(dict(name=checked(name).name if name else None))


@frappe.whitelist(allow_guest=True,methods=["POST"])
@atomic_task_action
@controlled_write
def reveal(data):
    data=A.payload(data,("name","reason","request_id"));doc=checked(data.get("name"))
    if not can_reveal(doc):A.fail("缺少 Patient 的敏感信息查看（Mask）权限。",frappe.PermissionError)
    reason=A.text(data.get("reason"),1000);request_id=A.text(data.get("request_id"),80)
    receipt(doc,request_id,"reveal",digest(data),reason,[])
    return A.no_store({k:doc.get(k) for k in reveal_fields(doc)})
