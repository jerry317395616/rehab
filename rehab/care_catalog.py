"""Permission-aware clinical form publication and dictionary review."""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import get_datetime, now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest, validate_note
from rehab.care_rules import build_schema, care_operation
from rehab.permissions import ROLES, is_manager
from rehab.scheduling_writes import controlled_write


@business_whitelist()
def get_blueprints():
    require_access()
    from rehab.care_blueprints import blueprints
    return {"blueprints":blueprints(),"can_configure":is_manager()}


@business_whitelist(methods=["POST"])
@controlled_write
def create_from_blueprint(company,therapy_type,blueprint_id):
    require_access();require_company(company)
    if not is_manager():frappe.throw("仅康复管理者可创建配置草稿。",frappe.PermissionError)
    if not _visible_link("Therapy Type",therapy_type):frappe.throw("无权使用该治疗项目。",frappe.PermissionError)
    from rehab.care_blueprints import blueprints
    blueprint=next((row for row in blueprints() if row['id']==blueprint_id),None)
    if not blueprint:frappe.throw("记录蓝本无效。")
    frappe.db.sql("select name from `tabCompany` where name=%s for update",(company,))
    frappe.db.sql("select name from `tabTherapy Type` where name=%s for update",(therapy_type,))
    reference=blueprint['reference']+"\n蓝本："+blueprint['id']+" / "+blueprint['version']+"\n"+blueprint['source']
    existing=frappe.db.sql("select name from `tabRehab Clinical Template` where company=%s and therapy_type=%s "
        "and kind=%s and clinical_reference=%s and status!='Discarded' order by creation limit 1 for update",
        (company,therapy_type,blueprint['kind'],reference),as_dict=True)
    if existing:
        doc=frappe.get_doc("Rehab Clinical Template",existing[0].name);doc.check_permission("read")
        return {"name":doc.name,"reused":True}
    category=None
    if blueprint['kind']=="TCM":
        key=digest([company,blueprint['id']])
        names=frappe.db.sql("select name from `tabRehab TCM Category` where category_key=%s for update",(key,),as_dict=True)
        if names:category=names[0].name
        else:
            category=frappe.get_doc({"doctype":"Rehab TCM Category","company":company,"category_code":blueprint['id'],
                "category_name":blueprint['category_name'],"enabled":1,"description":reference}).insert().name
    doc=frappe.get_doc({"doctype":"Rehab Clinical Template","company":company,"therapy_type":therapy_type,
        "kind":blueprint['kind'],"category":category,"template_title":blueprint['title'],"clinical_reference":reference,
        "form_fields":blueprint['fields']}).insert()
    return {"name":doc.name,"reused":False}


def rule(function,*args,**kwargs):
    try:return function(*args,**kwargs)
    except ValueError as error:frappe.throw(str(error))


def require_access():
    if frappe.session.user=="Guest" or not (is_manager() or ROLES.intersection(business_functions())):
        frappe.throw("当前账号没有康复临床工作权限。",frappe.PermissionError)


def require_company(company):
    if not _visible_link("Company",company):frappe.throw("无权使用所选机构。",frappe.PermissionError)


def check_version(doc,value):
    try:
        matches=bool(value) and str(get_datetime(doc.modified))==str(get_datetime(value))
    except (TypeError,ValueError,OverflowError):
        matches=False
    if not matches:
        frappe.throw("记录已被其他人员修改，请刷新后重试。",frappe.TimestampMismatchError)


def can_review(kind):
    roles=set(business_functions())
    return bool(roles.intersection({"Rehab Physician","Rehab Clinical Reviewer"} if kind=="TCM" else {"Rehab Physician","Rehab Clinical Reviewer","Rehab Nurse"}))


def effective_template(company,therapy_type,kind,required=False,lock=False):
    rows=(frappe.db.sql("select name from `tabRehab Clinical Template` where company=%s and therapy_type=%s "
        "and kind=%s and status='Published' limit 2 for update",(company,therapy_type,kind),as_dict=True)
        if lock else frappe.get_all("Rehab Clinical Template",filters={"company":company,"therapy_type":therapy_type,
        "kind":kind,"status":"Published"},fields=["name"],limit_page_length=2))
    if len(rows)>1:frappe.throw("同一项目存在多个当前临床表单，请联系管理员处理。")
    if not rows:
        if required:frappe.throw("该项目尚无经院内临床审核发布的表单。")
        return None
    doc=frappe.get_doc("Rehab Clinical Template",rows[0].name)
    doc.check_permission("read")
    require_company(company)
    if kind=="TCM":
        category=frappe.get_doc("Rehab TCM Category",doc.category)
        if not category.enabled:frappe.throw("该中医分类已停用，请联系管理员核对临床配置。")
    return doc


def requires_tcm_record(company,therapy_type):
    # Withdrawing the active form must never make an already classified
    # project silently fall back to the unclassified execution path.
    return bool(frappe.db.exists("Rehab Clinical Template",{"company":company,"therapy_type":therapy_type,
        "kind":"TCM","status":["in",["Published","Superseded","Withdrawn"]]}))


@business_whitelist()
def get_template_options(name):
    require_access();doc=frappe.get_doc("Rehab Clinical Template",name);doc.check_permission("read");require_company(doc.company)
    return {"can_publish":doc.status=="Draft" and can_review(doc.kind),
        "can_clone":is_manager() and doc.status!="Discarded","can_withdraw":doc.status in ("Published","Superseded") and can_review(doc.kind)}


@business_whitelist(methods=["POST"])
@controlled_write
def publish_template(name,expected_modified,review_note):
    require_access()
    original=frappe.get_doc("Rehab Clinical Template",name)
    original.check_permission("read");require_company(original.company)
    if not can_review(original.kind):frappe.throw("当前账号不具备该类表单的院内临床审核角色。",frappe.PermissionError)
    # One project lock serializes publication and eliminates ambiguous active versions.
    frappe.db.sql("select name from `tabTherapy Type` where name=%s for update",(original.therapy_type,))
    doc=frappe.get_doc("Rehab Clinical Template",name,for_update=True);check_version(doc,expected_modified)
    if doc.status!="Draft":frappe.throw("只能发布表单草稿。")
    note=rule(validate_note,review_note,"院内审核说明",required=True,maximum=2000)
    if not (doc.clinical_reference or "").strip():frappe.throw("请先填写院内临床规范或表单依据。")
    schema=rule(build_schema,doc.as_dict())
    if doc.kind=="TCM":
        from rehab.project_tcm import configured
        binding=configured([doc.therapy_type],lock=True).get(doc.therapy_type,{}).get(doc.company)
        if binding and binding!=doc.category:frappe.throw("表单分类须与该机构的治疗项目标签一致。")
        category=frappe.get_doc("Rehab TCM Category",doc.category,for_update=True)
        category.check_permission("read")
        if category.company!=doc.company or not category.enabled:frappe.throw("请选择同机构启用的中医分类。")
        schema["category_name"]=category.category_name
    previous=frappe.db.sql("select name from `tabRehab Clinical Template` where company=%s and therapy_type=%s "
        "and kind=%s and status='Published' for update",(doc.company,doc.therapy_type,doc.kind),as_dict=True)
    with care_operation("template_status"):
        for row in previous:
            old=frappe.get_doc("Rehab Clinical Template",row.name,for_update=True)
            old.status="Superseded";old.save(ignore_permissions=True)
    with care_operation("template_publish"):
        doc.status="Published";doc.schema_json=json.dumps(schema,ensure_ascii=False,sort_keys=True)
        doc.schema_digest=digest(schema);doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime();doc.review_note=note
        doc.save(ignore_permissions=True)
    return {"name":doc.name,"status":doc.status,"revision":doc.revision,"modified":str(doc.modified)}


@business_whitelist(methods=["POST"])
@controlled_write
def clone_template(name):
    require_access()
    if not is_manager():frappe.throw("仅康复管理者可创建表单新版本。",frappe.PermissionError)
    old=frappe.get_doc("Rehab Clinical Template",name,for_update=True);old.check_permission("read");require_company(old.company)
    if old.status=="Discarded":frappe.throw("已作废草稿不能复制。")
    # Lock the first version, shared by every branch in this version family.
    family=frappe.db.sql("select name,revision from `tabRehab Clinical Template` where family_key=%s order by revision for update",
        (old.family_key,),as_dict=True)
    doc=frappe.copy_doc(old);doc.family_key=old.family_key
    doc.revision=max(row.revision for row in family)+1;doc.previous_template=old.name
    with care_operation("template_clone"):doc.insert(ignore_permissions=True)
    return {"name":doc.name,"revision":doc.revision}


@business_whitelist(methods=["POST"])
@controlled_write
def withdraw_template(name,expected_modified,reason):
    require_access();doc=frappe.get_doc("Rehab Clinical Template",name,for_update=True)
    doc.check_permission("read");require_company(doc.company);check_version(doc,expected_modified)
    if not can_review(doc.kind):frappe.throw("仅具备相应临床审核角色的人员可停用表单。",frappe.PermissionError)
    if doc.status not in ("Published","Superseded"):frappe.throw("该表单当前不可停用。")
    reason=rule(validate_note,reason,"停用原因",required=True,maximum=2000)
    with care_operation("template_status"):
        doc.status="Withdrawn";doc.review_note=reason;doc.save(ignore_permissions=True)
    return {"name":doc.name,"status":doc.status}


@business_whitelist(methods=["POST"])
@controlled_write
def review_dictionary(name,expected_modified,enabled,review_note):
    require_access()
    if not can_review("TCM"):frappe.throw("字典核验须由院内临床审核人员执行。",frappe.PermissionError)
    if enabled not in (0,1,"0","1",False,True):frappe.throw("字典启用状态无效。")
    doc=frappe.get_doc("Rehab Acupoint",name,for_update=True);doc.check_permission("read");require_company(doc.company)
    if doc.archived_at:frappe.throw("已删除词条不能核验启用。")
    check_version(doc,expected_modified);note=rule(validate_note,review_note,"字典核验说明",required=True,maximum=2000)
    if enabled in (1,"1",True) and not ((doc.source_reference or "").strip() and (doc.source_version or "").strip()):frappe.throw("字典启用前须填写来源、授权依据与版本。")
    with care_operation("dictionary_review"):
        doc.enabled=int(enabled)
        doc.reviewed_by=frappe.session.user if doc.enabled else None
        doc.reviewed_at=now_datetime() if doc.enabled else None
        doc.review_note=note
        doc.save(ignore_permissions=True)
    return {"name":doc.name,"enabled":doc.enabled}


@business_whitelist()
def search_dictionary(company,search="",entry_kind=None,meridian=None,page=1):
    return dictionary_entries(company,search,entry_kind,meridian,page)


def dictionary_entries(company,search="",entry_kind=None,meridian=None,page=1,names=None):
    require_access();require_company(company)
    from rehab.assessment_rules import integer
    page=rule(integer,page,"页码")
    if page<1:frappe.throw("页码无效。")
    search=rule(validate_note,search or "","检索词",maximum=100)
    filters={"company":company,"enabled":1}
    if names is not None:
        if not names:return {"entries":[],"has_more":False,"page":page}
        filters['name']=['in',sorted(names)]
    if entry_kind:
        if entry_kind not in ("Meridian","Body","Ear"):frappe.throw("无效的词条类型。")
        filters['entry_kind']=entry_kind
    if meridian:filters['meridian']=meridian
    alternatives=None
    if search:
        search=search.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")
        alternatives=[["Rehab Acupoint",key,"like","%"+search+"%"] for key in ("entry_name","standard_code","aliases","pinyin")]
    rows=frappe.get_list("Rehab Acupoint",filters=filters,or_filters=alternatives,
        fields=["name","entry_name","standard_code","entry_kind","meridian","source_version"],
        order_by="entry_kind asc,standard_code asc",limit_start=(page-1)*30,limit_page_length=31)
    return {"entries":rows[:30],"has_more":len(rows)>30,"page":page}
