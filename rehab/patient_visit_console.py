"""Scoped native visits, registration drafts and explicit clinical completion."""
import json
import re
import frappe
from frappe.utils import getdate, get_datetime, get_time, now_datetime, strip_html
from rehab import charge_access as A
from rehab import patient_registration_console as R
from rehab import patient_visit_practitioners as P
from rehab.assessment_rules import digest
from rehab.patient_visit_guard import operation, has_rehab_links, started
from rehab.scheduling_writes import atomic_task_action, controlled_write

PE = "Patient Encounter"
IP = "Inpatient Record"
BASE = ("patient", "company", "practitioner", "appointment_type", "appointment", "encounter_date", "encounter_time", "rehab_visit_type", "rehab_visit_reason")
CLINICAL = ("symptoms", "diagnosis", "encounter_comment")
STRUCTURE = ("patient", "company", "medical_department")
PRESCRIPTIONS = ("drug_prescription", "lab_test_prescription", "procedure_prescription", "therapies")
LABELS = dict(patient="患者", company="机构", practitioner="接诊医生", medical_department="接诊科室", appointment_type="接诊类型", appointment="关联预约", encounter_date="接诊日期", encounter_time="接诊时间", rehab_visit_type="初诊／复诊", rehab_visit_reason="就诊原因", symptoms="主诉", diagnosis="诊断", encounter_comment="接诊说明")


def ref(key):
    key = A.text(key, 145)
    prefix, separator, name = key.partition(":")
    if not separator or prefix not in ("pe", "ip") or not name:A.fail("就诊编号无效。")
    return (PE if prefix == "pe" else IP), A.text(name)


def readable(dt):
    required=STRUCTURE+(("inpatient_record","emergency_record") if dt==PE else ())
    return A.can(dt, "read") and set(required).issubset(A.fields(dt, required))


def source_dictionaries():
    return all(A.can(dt,"read") for dt in ("Company","Medical Department","Healthcare Practitioner","Appointment Type"))


def has_readable_visit_source():
    return any(readable(dt) for dt in (PE, IP))


def access():
    R.access()
    if not has_readable_visit_source():A.fail("缺少门诊接诊或住院记录读取权限。", frappe.PermissionError)


def source(doc,cache=None):
    if not readable(doc.doctype):A.fail("缺少就诊来源字段权限。", frappe.PermissionError)
    if not doc.patient or not doc.company:A.fail("就诊来源缺少患者或机构，请由授权人员核实。",frappe.PermissionError)
    def read(dt,name):
        key=(dt,name)
        if cache is not None and key in cache:
            if cache[key] is None:A.fail("当前账号无权访问就诊来源。",frappe.PermissionError)
            return cache[key]
        try:value=R.checked(name) if dt=="Patient" else A.checked(dt,name)
        except frappe.PermissionError:
            if cache is not None:cache[key]=None
            raise
        if cache is not None:cache[key]=value
        return value
    person = read("Patient",doc.patient)
    read("Company", doc.company)
    if doc.medical_department:read("Medical Department", doc.medical_department)
    return person


def checked(key, right="read", lock=False):
    access();dt, name = ref(key)
    if dt == PE and right in ("read", "write") and P.registrar_scope(frappe.session.user):
        A.require(PE, "read")
        if not P.encounter_names({"name": name}, limit=1):
            A.fail("当前账号无权访问此门诊接诊。", frappe.PermissionError)
        doc = frappe.get_doc(PE, name, for_update=lock)
        if not P.can_access_encounter(doc, "read") or (right == "write" and not P.can_access_encounter(doc, right)):
            A.fail("当前账号无权办理此门诊接诊。", frappe.PermissionError)
    else:
        doc = A.checked(dt, name, right, lock)
    if dt==PE and (doc.inpatient_record or doc.emergency_record):A.fail("该接诊属于住院或急诊临床记录，请通过对应就诊来源核对。")
    source(doc)
    return doc


def clinical_actor(doc):
    if not A.can(PE, "write", doc) or not doc.practitioner:return False
    value = frappe.db.get_value("Healthcare Practitioner", doc.practitioner, ["status", "user_id"], as_dict=True)
    return bool(value and value.status == "Active" and value.user_id == frappe.session.user)


def occurred(doc):
    try:return bool(doc.encounter_date and doc.encounter_time is not None and get_datetime(str(doc.encounter_date)+" "+str(get_time(doc.encounter_time)))<=now_datetime())
    except (ValueError,TypeError,OverflowError):return False


def limitation(doc):
    if doc.doctype != PE:return "住院记录在本入口只读，入院、转科及出院沿用住院管理。"
    if doc.docstatus:return "接诊已提交或作废，保留历史查看。"
    if doc.status not in (None, "", "Open"):return "该接诊已进入其他临床处理阶段。"
    if doc.submit_orders_on_save or any(doc.get(k) for k in PRESCRIPTIONS) or doc.invoiced:
        return "该接诊含处方、自动开单配置或收费依据，本轮入口保留查看。"
    if doc.inpatient_record or doc.emergency_record:return "该接诊属于住院或急诊来源，本轮门诊登记入口保留查看。"
    return ""


def writable(doc=None, *, queue_redirect=False):
    from rehab.outpatient_queue import current
    fields = A.fields(PE, BASE + CLINICAL, "write")
    if doc and not clinical_actor(doc):fields = [k for k in fields if k not in CLINICAL]
    if doc and (started(doc.name) or has_rehab_links(doc.name) or (not queue_redirect and current(doc))):fields = [k for k in fields if k not in ("patient", "company", "practitioner", "appointment", "encounter_date", "encounter_time")]
    if doc:fields = [k for k in fields if k not in ("patient", "company")]
    return fields


def practitioner_name(name):
    if not name or not A.can("Healthcare Practitioner", "read"):return None
    if "practitioner_name" not in A.fields("Healthcare Practitioner", ("practitioner_name",)):return None
    try:return A.checked("Healthcare Practitioner", name).practitioner_name
    except frappe.PermissionError:return None


def medical_index_cancellable(doc):
    # Native cancellation removes its generated history index. Require the
    # native right on that exact derived record, never elevate the caller.
    for name in frappe.get_all("Patient Medical Record",filters={"reference_name":doc.name},pluck="name"):
        try:index=A.checked("Patient Medical Record",name,"delete")
        except frappe.PermissionError:return False
        if index.reference_doctype!=PE or index.patient!=doc.patient:return False
    return True


def public(doc,person=None):
    person = person or source(doc);view = R.public(person);fields = set(A.fields(doc.doctype, BASE + CLINICAL + ("status", "discharge_datetime", "admitted_datetime", "primary_practitioner")))
    key = ("pe:" if doc.doctype == PE else "ip:") + doc.name
    doctor = doc.practitioner if doc.doctype == PE and "practitioner" in fields else doc.primary_practitioner if doc.doctype==IP and "primary_practitioner" in fields else None
    doctor_name = practitioner_name(doctor)
    if doctor and not doctor_name and P.registered_scope(doc) and "practitioner_name" in A.fields(
        doc.doctype, ("practitioner_name",),
    ):
        doctor_name = doc.get("practitioner_name")
    row = dict(key=key,name=doc.name,kind="outpatient" if doc.doctype==PE else "inpatient",patient=doc.patient,patient_name=person.patient_name,sex=frappe._(view["sex"]) if view.get("sex") else None,age=view.get("age"),company=doc.company,department=doc.medical_department,practitioner=doctor if doctor_name else None,practitioner_name=doctor_name,date=(str(doc.encounter_date or "") if "encounter_date" in fields else "") if doc.doctype==PE else (str(doc.admitted_datetime or "") if "admitted_datetime" in fields else ""),time=str(doc.encounter_time or "") if doc.doctype==PE and "encounter_time" in fields else "",end_date=str(doc.discharge_datetime or "") if doc.doctype==IP and "discharge_datetime" in fields else None,status=doc.status if "status" in fields else None,docstatus=doc.docstatus,modified=str(doc.modified),limitation=limitation(doc))
    for k in BASE:
        if k in fields:row[k]=str(doc.get(k)) if doc.get(k) is not None else None
    row["can_edit"] = doc.doctype == PE and not row["limitation"] and source_dictionaries() and P.can_access_encounter(doc, "write") and bool(writable(doc))
    ready = bool(row["can_edit"] and occurred(doc) and clinical_actor(doc))
    row["can_complete"] = bool(ready and A.can(PE, "submit", doc))
    if ready and row["can_complete"]:
        from rehab.outpatient_queue import current, strict
        event = current(doc).get("event")
        if (event in ("withdraw", "miss", "absent") or strict() and event in (None,"redirect")) and not started(doc.name) and not has_rehab_links(doc.name):
            row["can_complete"] = False
            row["completion_blocker"] = "请先在候诊管理核实到诊，再办理接诊。"
    if ready and not row["can_complete"] and not row.get("completion_blocker"):
        row["completion_blocker"] = (
            "完成接诊需要门诊接诊（Patient Encounter）的提交权限。请联系医院管理员核对本次接诊的授权。"
        )
    row["can_cancel"] = bool(doc.doctype==PE and doc.docstatus==1 and clinical_actor(doc) and A.can(PE,"cancel",doc) and not has_rehab_links(doc.name) and not any(doc.get(k) for k in PRESCRIPTIONS) and not doc.invoiced and medical_index_cancellable(doc))
    return row


def choices(dt, fields=("name",), filters=None, keyword="", limit=31):
    required=set(fields)-{"name"}
    if not A.can(dt,"read") or not required.issubset(A.fields(dt, required)):return []
    return A.query(dt,fields=list(dict.fromkeys(("name",*fields))),filters=filters or {},or_filters=[[dt,k,"like",A.like(keyword)] for k in fields] if keyword else None,order_by="name",limit=limit)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_options():
    access()
    def simple(dt):return [dict(value=r.name,label=r.name) for r in choices(dt,limit=None)]
    from rehab.role_catalog import PHYSICIAN
    from rehab.intake_hub import operator
    intake_scope=P.registrar_scope(frappe.session.user)
    return A.no_store(dict(intake_scope=dict(company=intake_scope.company,departments=intake_scope.departments) if intake_scope else None,can_intake_services=operator() and A.can(PE,"create") and {"sex","dob"}.issubset(R.fields()),can_consult=PHYSICIAN in A.roles(),can_create=readable(PE) and A.can(PE,"create") and source_dictionaries() and set(("patient","company","practitioner","appointment_type","encounter_date","encounter_time","rehab_visit_reason")).issubset(writable()),can_read_outpatient=readable(PE),can_read_inpatient=readable(IP),write_fields=[k for k in writable() if k not in CLINICAL],clinical_fields=list(CLINICAL),companies=simple("Company"),departments=simple("Medical Department"),appointment_types=simple("Appointment Type"),site_now=str(now_datetime()),states={PE:frappe.get_meta(PE).get_field("status").options.strip().splitlines(),IP:frappe.get_meta(IP).get_field("status").options.strip().splitlines()}))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def references(kind, keyword="", patient="", company="", department="", practitioner="", date=""):
    access();keyword=A.text(keyword,120,empty=True)
    if kind=="patient":
        return A.no_store([dict(value=r.name,label=r.name+" · "+r.patient_name) for r in choices("Patient",("name","patient_name"),{"status":"Active"},keyword)])
    if kind=="practitioner":
        if patient:R.checked(patient)
        if company:A.checked("Company",company)
        if department:A.checked("Medical Department",department)
        return A.no_store(P.options(company, patient, department, keyword))
    if kind in ("diagnosis","complaint"):
        dt="Diagnosis" if kind=="diagnosis" else "Complaint"
        return A.no_store([dict(value=r.name,label=r.name) for r in choices(dt,("name",),keyword=keyword)])
    if kind=="appointment":
        if not patient or not company:return []
        R.checked(patient);A.checked("Company",company)
        fields=("patient","company","practitioner","department","appointment_type","appointment_date","appointment_time","status","inpatient_record","emergency_record")
        if not A.can("Patient Appointment","read") or not set(fields).issubset(A.fields("Patient Appointment",fields)):return []
        filters=dict(patient=patient,company=company,status=["in",["Scheduled","Open","Confirmed","Checked In"]],inpatient_record=["is","not set"],emergency_record=["is","not set"])
        if practitioner:filters["practitioner"]=practitioner
        if date:filters["appointment_date"]=date
        rows=choices("Patient Appointment",("name",*fields),filters)
        return A.no_store([dict(value=r.name,label=r.name+" · "+str(r.appointment_date)+" "+str(r.appointment_time or ""),appointment_type=r.appointment_type,date=str(r.appointment_date),time=str(r.appointment_time or "")) for r in rows if not frappe.db.exists(PE,{"appointment":r.name,"docstatus":["!=",2]})][:30])
    A.fail("关联选项类型无效。")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_visits(keyword="",patient="",company="",department="",practitioner="",kind="all",view="all",status="",date_from="",date_to="",current=1,page_size=20):
    notice = ""
    if kind == "all" and (view == "today" or date_from or date_to) and readable(PE) and readable(IP):
        outpatient_date = "encounter_date" in A.fields(PE, ("encounter_date",))
        inpatient_date = "admitted_datetime" in A.fields(IP, ("admitted_datetime",))
        if outpatient_date != inpatient_date:
            kind = "outpatient" if outpatient_date else "inpatient"
            included, excluded = ("门诊", "住院") if outpatient_date else ("住院", "门诊")
            notice = f"按日期仅显示{included}记录。当前账号无权按{excluded}日期查询，可在「全部就诊」清除日期条件后查看已授权记录。"
    state = status.removeprefix("reception:") if isinstance(status, str) and status in tuple("reception:" + k for k in ("waiting","active","called","absent","missed","withdrawn","registered")) else ""
    rows = visit_rows(keyword, patient, company, department, (practitioner,) if practitioner else (),
                      kind, view, "" if state else status, date_from, date_to)
    result = visit_page(rows, current, page_size, state)
    if notice:
        result["scope_notice"] = notice
    return result


@frappe.whitelist(methods=["GET"])
def intake_advice(patient, company):
    """Read-only guidance. Never infer authority from a prior encounter or create a link."""
    from rehab.intake_review import advice
    access()
    A.require(PE, "create")
    patient, company = A.text(patient), A.text(company)
    R.checked(patient)
    A.checked("Company", company)
    return A.no_store(advice(patient, company))


def visit_rows(keyword="", patient="", company="", department="", practitioners=(), kind="all",
               view="all", status="", date_from="", date_to="", patient_search=False):
    access()
    if kind not in ("all","outpatient","inpatient") or view not in ("all","today","current","history"):A.fail("就诊筛选无效。")
    for dt,value in (("Patient",patient),("Company",company),("Medical Department",department)):
        if value:A.checked(dt,value)
    for practitioner in practitioners:
        A.checked("Healthcare Practitioner", practitioner)
    keyword=A.text(keyword,120,empty=True);rows=[];scope_cache={}
    patient_names = None
    if patient_search and keyword:
        pattern = A.like(keyword)
        patient_names = [row.name for row in A.query(
            "Patient", fields=["name"], or_filters={"name": ["like", pattern], "patient_name": ["like", pattern]},
            limit=None,
        )]
        if not patient_names:
            return []
    if date_from and date_to and getdate(date_from)>getdate(date_to):A.fail("开始日期不能晚于结束日期。")
    for dt,label,date_field,doctor_field in ((PE,"outpatient","encounter_date","practitioner"),(IP,"inpatient","admitted_datetime","primary_practitioner")):
        if kind not in ("all",label) or not readable(dt):continue
        required=("status",)
        if not set(required).issubset(A.fields(dt,required)):continue
        date_allowed=date_field in A.fields(dt,(date_field,))
        if not date_allowed and (view=="today" or date_from or date_to):A.fail("缺少该就诊来源的日期字段读取权限，请移除日期条件或联系管理员。",frappe.PermissionError)
        filters={"inpatient_record":["is","not set"],"emergency_record":["is","not set"]} if dt==PE else {}
        doctor_filter = ["in", list(practitioners)] if practitioners else None
        patient_filter = patient or (["in", patient_names] if patient_names is not None else None)
        for field,value in (("patient",patient_filter),("company",company),("medical_department",department),(doctor_field,doctor_filter),("status",status)):
            if value:
                if field not in A.fields(dt,(field,)):A.fail("缺少筛选字段权限。",frappe.PermissionError)
                filters[field]=value
        if view in ("current","history"):
            states=(["Open","Ordered"] if dt==PE else ["Admitted","Discharge Scheduled"]) if view=="current" else (["Completed","Cancelled"] if dt==PE else ["Discharged","Cancelled"])
            if status and status not in states:continue
            if not status:filters["status"]=["in",states]
        start=str(getdate()) if view=="today" else str(getdate(date_from)) if date_from else ""
        end=str(getdate()) if view=="today" else str(getdate(date_to)) if date_to else ""
        if start and end:filters[date_field]=["between",[start,end+" 23:59:59" if dt==IP else end]]
        elif start:filters[date_field]=[">=",start]
        elif end:filters[date_field]=["<=",end+" 23:59:59" if dt==IP else end]
        order_by = date_field+" desc,name" if date_allowed else "name desc"
        candidates = P.encounter_names(filters, limit=10001, order_by=order_by) if dt == PE else A.query(
            dt, fields=["name"], filters=filters, limit=10001, order_by=order_by,
        )
        if len(candidates)>10000:A.fail("就诊记录超过完整查询范围，请按机构或日期缩小范围。")
        for r in candidates:
            if len(rows)>10000:A.fail("就诊记录超过完整查询范围，请按机构或日期缩小范围。")
            try:
                if dt == PE and P.registrar_scope(frappe.session.user):
                    doc = frappe.get_doc(dt, r.name)
                    if not P.can_access_encounter(doc, "read"):
                        continue
                else:
                    doc = A.checked(dt, r.name)
                person = source(doc, scope_cache)
            except frappe.PermissionError:continue
            if keyword and not patient_search and not any(keyword.casefold() in str(v or "").casefold() for v in (doc.name,person.name,person.patient_name)):continue
            order=str(doc.get(date_field) or "") if date_allowed else ""
            if dt==PE and "encounter_time" in A.fields(dt,("encounter_time",)) and doc.encounter_time is not None:
                try:order+=" "+str(get_time(doc.encounter_time))
                except (ValueError,TypeError):pass
            rows.append((doc,person,order))
    if len(rows)>10000:A.fail("就诊记录超过完整查询范围，请按机构或日期缩小范围。")
    rows.sort(key=lambda r:(r[2],r[0].name,r[0].doctype),reverse=True)
    return rows


def visit_page(rows, current, page_size, state=""):
    from rehab.doctor_reception import reception_states

    size = A.integer(page_size)
    offset = (A.integer(current, 1, 100000) - 1) * size
    states, _ = reception_states(rows if state else rows[offset:offset + size])
    if state:
        rows = [row for row in rows if row[0].doctype == PE and states[row[0].name] == state]
    data = [public(doc, person) for doc, person, _ in rows[offset:offset + size]]
    for row in data:
        if row["kind"] == "outpatient":
            row["reception_state"] = states[row["name"]]
    return A.no_store(dict(data=data, total=len(rows), success=True))


def related(doc):
    key=("pe:" if doc.doctype==PE else "ip:")+doc.name;field="patient_encounter" if doc.doctype==PE else "inpatient_record";result={};orders=[]
    result["consultations"]=dict(available=False,rows=[])
    consultation_fields=STRUCTURE+("inpatient_record","encounter_date","encounter_time","status")
    if doc.doctype==IP and readable(PE) and set(consultation_fields).issubset(A.fields(PE,consultation_fields)):
        consultations=[]
        for row in A.query(PE,fields=["name"],filters={"inpatient_record":doc.name,"patient":doc.patient,"company":doc.company},order_by="encounter_date desc,encounter_time desc,name",limit=101):
            try:consultation=A.checked(PE,row.name);source(consultation)
            except frappe.PermissionError:continue
            consultations.append(dict(name=consultation.name,status=consultation.status,date=str(consultation.encounter_date)+" "+str(consultation.encounter_time),doctor=practitioner_name(consultation.practitioner) if "practitioner" in A.fields(PE,("practitioner",)) else None,note=strip_html(consultation.encounter_comment or "") if "encounter_comment" in A.fields(PE,("encounter_comment",)) else None))
        result["consultations"]=dict(available=True,rows=consultations[:100],truncated=len(consultations)>100)
    for bucket,dt,extra in (("orders","Rehab Order",("therapy_type","status","start_date","end_date")),("assessments","Rehab Assessment Task",("status","stage")),("episodes","Rehab Patient Episode",("title","status"))):
        if dt=="Rehab Patient Episode":
            result[bucket]=dict(available=False,rows=[],notice="康复诊疗过程沿用独立的来源与访问权限。");continue
        required=("patient","company",field,*extra)
        if not A.can(dt,"read") or not set(required).issubset(A.fields(dt,required)):
            result[bucket]=dict(available=False,rows=[]);continue
        values=[]
        for r in A.query(dt,fields=["name",*required],filters={"patient":doc.patient,"company":doc.company,field:doc.name},order_by="creation desc",limit=101):
            try:A.checked(dt,r.name)
            except frappe.PermissionError:continue
            if dt=="Rehab Order":orders.append(r.name)
            values.append(dict(name=r.name,status=r.status,date=str(r.get("start_date") or ""),stage=r.get("stage")))
        result[bucket]=dict(available=True,rows=values[:100],truncated=len(values)>100)
    dt="Rehab Treatment Task";fields=("patient","company","rehab_order","status","starts_at")
    if A.can(dt,"read") and set(fields).issubset(A.fields(dt,fields)) and result["orders"]["available"]:
        rows=[]
        for r in A.query(dt,fields=["name",*fields],filters={"patient":doc.patient,"company":doc.company,"rehab_order":["in",orders]},order_by="starts_at desc",limit=101):
            try:A.checked(dt,r.name)
            except frappe.PermissionError:continue
            rows.append(dict(name=r.name,status=r.status,date=str(r.starts_at),order=r.rehab_order))
        result["treatments"]=dict(available=True,rows=rows[:100],truncated=len(rows)>100 or result["orders"].get("truncated",False))
    else:result["treatments"]=dict(available=False,rows=[])
    # Grouping records use their existing controlled reader; generic grants are not substituted.
    try:
        from rehab.patient_episode_api import read_episode
        episodes=[]
        for name in frappe.get_all("Rehab Patient Episode",filters={"patient":doc.patient,"company":doc.company,"encounter_key":key},pluck="name",limit_page_length=101):
            try:episode,_,_=read_episode(name)
            except frappe.PermissionError:continue
            episodes.append(dict(name=episode.name,title=episode.title,status=episode.status))
        result["episodes"]=dict(available=bool(episodes),rows=episodes[:100],truncated=len(episodes)>100)
    except frappe.PermissionError:pass
    return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_detail(key):
    doc=checked(key);fields=A.fields(doc.doctype,BASE+CLINICAL+STRUCTURE)
    values={k:doc.get(k) for k in fields if k not in CLINICAL}
    for field,child_key in (("symptoms","complaint"),("diagnosis","diagnosis")):
        child="Patient Encounter Symptom" if field=="symptoms" else "Patient Encounter Diagnosis"
        if field in fields and child_key in A.fields(child,(child_key,),parent=PE):values[field]=[r.get(child_key) for r in doc.get(field)]
    if "encounter_comment" in fields:values["encounter_comment"]=strip_html(doc.encounter_comment or "")
    events=[];allowed=set(fields) | {"queue_ticket","mode"}
    for r in frappe.get_all(R.OP,filters={"encounter_key":key,"action":["like","patient_visit_%"]},fields=["name","actor","creation","action","extra_json"],order_by="creation desc",limit_page_length=100):
        if r.action=="patient_visit_ward_accept" and r.actor!=frappe.session.user:continue
        extra=json.loads(r.extra_json or "{}");events.append(dict(name=r.name,actor=r.actor,date=str(r.creation),action=r.action.removeprefix("patient_visit_"),reason=extra.get("reason"),changes=[c for c in extra.get("changes",[]) if c["field"] in allowed]))
    row = public(doc)
    from rehab.role_catalog import PHYSICIAN
    if doc.doctype == PE:
        from rehab.doctor_reception import reception_states
        row["reception_state"] = reception_states([(doc, None, "")])[0][doc.name]
        candidate = (not doc.docstatus and row["reception_state"] in ("waiting","called","active")
                     and occurred(doc) and clinical_actor(doc))
    else:
        candidate = (doc.status in ("Admitted","Discharge Scheduled") and not doc.discharge_datetime
                     and row["practitioner"] and frappe.db.get_value("Healthcare Practitioner",row["practitioner"],"user_id")==frappe.session.user)
    row["can_request_consult"] = bool(candidate and doc.medical_department and PHYSICIAN in A.roles())
    return A.no_store(dict(row=row,values=values,related=related(doc),history=events))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_edit_context(key):
    doc=checked(key,"write")
    if limitation(doc):A.fail(limitation(doc))
    allowed=writable(doc);detail=get_detail(key)
    return A.no_store(dict(row=detail["row"],values={k:detail["values"].get(k) for k in allowed},write_fields=allowed))


def plain(value, maximum=2000):
    if not isinstance(value,str) or not value.strip() or len(value)>maximum or any(ord(c)<32 and c not in "\n\r\t" for c in value):A.fail("请填写有效且未超长的说明。")
    return value.strip()


def prepare(data,lock=False):
    access();new=not data.get("key")
    if new:A.require(PE,"create");doc=frappe.new_doc(PE);doc.status="Open";doc.source="Direct";doc.submit_orders_on_save=0
    else:
        doc=checked(data["key"],"write",lock);A.version(doc,data.get("modified"))
        if limitation(doc):A.fail(limitation(doc))
    values=A.payload(data.get("values",{}),BASE+CLINICAL);allowed=writable(doc if not new else None, queue_redirect=data.get("queue_redirect", False))
    if any(k not in allowed for k in values):A.fail("提交包含未授权修改的接诊字段。",frappe.PermissionError)
    if not new and set(values).intersection(CLINICAL):
        from rehab.outpatient_queue import check_care
        check_care(doc,lock)
    before={k:("[]" if new else json.dumps([r.as_dict() for r in doc.get(k) or []],default=str)) if k in ("diagnosis","symptoms") else ("" if new else str(doc.get(k) or "")) for k in values}
    before["medical_department"]="" if new else str(doc.medical_department or "")
    for key,value in values.items():
        if key in ("symptoms","diagnosis"):
            child="Patient Encounter Symptom" if key=="symptoms" else "Patient Encounter Diagnosis";field="complaint" if key=="symptoms" else "diagnosis";dt="Complaint" if key=="symptoms" else "Diagnosis"
            if field not in A.fields(child,(field,),"write",parent=PE):A.fail("缺少临床子表字段修改权限。",frappe.PermissionError)
            if not isinstance(value,list) or len(value)>30 or any(not isinstance(v,str) for v in value) or len(set(value))!=len(value):A.fail("主诉或诊断选项无效。")
            for name in value:A.checked(dt,name)
            doc.set(key,[{field:v} for v in value]);continue
        if key in ("rehab_visit_reason","encounter_comment"):value=plain(value) if value else None
        elif value:value=A.text(value)
        else:value=None
        if key=="rehab_visit_type" and value not in ("初诊","复诊"):A.fail("请选择初诊或复诊。")
        doc.set(key,value)
    for key in ("patient","company","practitioner","appointment_type","encounter_date","encounter_time","rehab_visit_type","rehab_visit_reason"):
        if not doc.get(key):A.fail("请填写患者、机构、接诊类型、医生、日期时间、初复诊和就诊原因。")
    if new:
        from rehab.organization_profiles import require_enabled
        require_enabled(doc.company,lock)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",str(doc.encounter_date)) or not re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?",str(doc.encounter_time)):A.fail("接诊日期或时间格式无效。")
    try:at=get_datetime(str(doc.encounter_date)+" "+str(get_time(doc.encounter_time)))
    except (ValueError,TypeError,OverflowError):A.fail("接诊日期或时间无效。")
    if at>now_datetime():A.fail("实际接诊时间不能晚于当前时间；未来安排请使用预约。")
    doc.encounter_date=str(at.date());doc.encounter_time=str(at.time())
    person=R.checked(doc.patient,lock=lock)
    if person.status!="Active":A.fail("该患者档案未启用，请先按原生患者登记规则核实。")
    if person.dob and getdate(person.dob)>at.date():A.fail("接诊日期不能早于患者出生日期。")
    A.checked("Company",doc.company)
    doctor = P.selected(doc.practitioner, doc.company, doc.patient, lock)
    A.checked("Medical Department",doctor.department);A.checked("Appointment Type",doc.appointment_type)
    doc.medical_department=doctor.department;doc.patient_name=person.patient_name;doc.practitioner_name=doctor.practitioner_name
    if any(k in CLINICAL for k in values) and not clinical_actor(doc):A.fail("临床记录须由有原生修改权限的本次接诊医生维护。",frappe.PermissionError)
    appointment_state=None
    if doc.appointment:
        apt=A.checked("Patient Appointment",doc.appointment,lock=lock)
        fields=("patient","company","practitioner","department","appointment_type","appointment_date","status","inpatient_record","emergency_record")
        if not set(fields).issubset(A.fields("Patient Appointment",fields)):A.fail("缺少预约来源字段权限。",frappe.PermissionError)
        if (apt.patient,apt.company,apt.practitioner,apt.appointment_type,str(apt.appointment_date))!=(doc.patient,doc.company,doc.practitioner,doc.appointment_type,str(doc.encounter_date)) or (apt.department and apt.department!=doctor.department) or apt.inpatient_record or apt.emergency_record or apt.status not in (("Scheduled","Open","Confirmed","Checked In","Closed") if not new else ("Scheduled","Open","Confirmed","Checked In")):A.fail("预约患者、机构、医生、科室、类型、日期或状态不一致。")
        duplicates=frappe.db.sql("select name from `tabPatient Encounter` where appointment=%s and name!=%s and docstatus!=2"+(" for update" if lock else ""),(doc.appointment,doc.name or ""),pluck=True)
        if duplicates:A.fail("该预约已有接诊，请使用已有记录。")
        appointment_state=str(apt.modified)
    if not new and any(field in values and before[field] != str(doc.get(field) or "") for field in ("patient","company","appointment","practitioner","encounter_date","encounter_time")):
        from rehab.outpatient_queue import current
        flow = current(doc,lock)
        if flow and (flow["event"]=="call" or flow["event"]=="recall" or
                     not data.get("queue_redirect") or set(values)!={"practitioner"}):
            A.fail("该门诊已有候诊记录，请在候诊管理中办理调整。")
    if not P.can_access_encounter(doc, "create" if new else "write"):
        A.fail("当前账号无权保存此门诊接诊。", frappe.PermissionError)
    return doc,before,new,appointment_state


def duplicate_state(doc,lock=False):
    rows=frappe.db.sql("select name from `tabPatient Encounter` where patient=%s and company=%s and medical_department=%s and docstatus=0 and coalesce(status,'Open')='Open' and name!=%s order by name"+(" for update" if lock else ""),(doc.patient,doc.company,doc.medical_department,doc.name or ""),pluck=True)
    candidates=[]
    for name in rows:
        try:candidates.append(public(checked("pe:"+name)))
        except frappe.PermissionError:continue
    return dict(has_possible_duplicates=bool(rows),candidates=candidates[:30]),digest(rows)


def changes(doc,before,values):
    result=[]
    for key in [*values,"medical_department"]:
        if key in ("symptoms","diagnosis"):
            field="complaint" if key=="symptoms" else "diagnosis"
            old=", ".join(r[field] for r in json.loads(before[key]));new=", ".join(r.get(field) for r in doc.get(key))
        else:old=before[key];new=str(doc.get(key) or "")
        if old!=new:result.append(dict(field=key,label=LABELS[key],before=old,after=new))
    return result


@frappe.whitelist(allow_guest=True,methods=["POST"])
@atomic_task_action
@controlled_write
def preview_save(data):
    data=A.payload(data,("key","modified","values","reason","request_id"));data["reason"]=plain(data.get("reason"));data["request_id"]=A.text(data.get("request_id"),80)
    doc,before,new,apt=prepare(data);report,fingerprint=duplicate_state(doc);delta=changes(doc,before,data["values"])
    if not new and not delta:A.fail("没有需要保存的变更。")
    token=frappe.generate_hash(length=40);frappe.cache.set_value("rehab_visit:"+token,dict(user=frappe.session.user,sid=frappe.session.sid,intent=data,duplicates=fingerprint,appointment=apt),expires_in_sec=300)
    return A.no_store(dict(token=token,changes=delta,**report,notice="已存在同患者、机构和科室的进行中门诊，请核实是否继续已有接诊。" if report["has_possible_duplicates"] else "确认后仅保存接诊草稿，关联预约保留当前状态。"))


def cached(data):
    token=A.text(data.get("token"),40);value=frappe.cache.get_value("rehab_visit:"+token)
    if not value or (value["user"],value["sid"])!=(frappe.session.user,frappe.session.sid):A.fail("预览已失效，请重新核对。",frappe.PermissionError)
    R.actor_lock();return value


def record(doc,request_id,action,fingerprint,reason,delta):
    from rehab.patient_v7_models import controlled
    key=("ip:" if doc.doctype==IP else "pe:")+doc.name
    with controlled():
        frappe.get_doc(dict(doctype=R.OP,actor=frappe.session.user,request_id="visit:"+request_id,action="patient_visit_"+action,request_digest=fingerprint,patient=doc.patient,encounter_key=key,target=doc.name,refs_json=json.dumps([dict(doctype=doc.doctype,name=doc.name)]),receipt_json=json.dumps(dict(key=key)),extra_json=json.dumps(dict(reason=reason,changes=delta),ensure_ascii=False))).insert(ignore_permissions=True)
    A.audit(doc,"患者就诊："+action,reason)


def replay(intent):
    row=frappe.db.get_value(R.OP,dict(actor=frappe.session.user,request_id="visit:"+intent["request_id"]),["encounter_key","request_digest"],as_dict=True,for_update=True)
    if not row:return None
    if row.request_digest!=digest(intent):A.fail("该请求编号已用于其他就诊内容。")
    checked(row.encounter_key);return A.no_store(dict(key=row.encounter_key,replayed=True))


@frappe.whitelist(allow_guest=True,methods=["POST"])
@atomic_task_action
@controlled_write
def confirm_save(data):
    data=A.payload(data,("token","duplicates_confirmed"));value=cached(data);intent=value["intent"]
    if value.get("action"):A.fail("预览操作不一致。")
    previous=replay(intent)
    if previous:return previous
    # A shared patient lock serializes same-patient registrations across actors.
    patient=intent["values"].get("patient") if not intent.get("key") else checked(intent["key"]).patient
    R.checked(patient,lock=True)
    doc,before,new,apt=prepare(intent,True);report,fingerprint=duplicate_state(doc,True)
    if fingerprint!=value["duplicates"] or apt!=value["appointment"]:A.fail("接诊或预约来源已变化，请重新预览。")
    if report["has_possible_duplicates"] and data.get("duplicates_confirmed") is not True:A.fail("请核实已有门诊并明确确认本次操作。")
    with operation(doc,"save"):
        doc.insert(ignore_permissions=True) if new else doc.save(ignore_permissions=True)
    checked("pe:"+doc.name)
    record(doc,intent["request_id"],"create" if new else "edit",digest(intent),intent["reason"],changes(doc,before,intent["values"]))
    return A.no_store(dict(key="pe:"+doc.name,replayed=False))


@frappe.whitelist(allow_guest=True,methods=["GET"])
def get_receipt(request_id):
    access();key=frappe.db.get_value(R.OP,dict(actor=frappe.session.user,request_id="visit:"+A.text(request_id,80)),"encounter_key")
    if key:checked(key)
    return A.no_store(dict(key=key))


@frappe.whitelist(allow_guest=True,methods=["POST"])
@atomic_task_action
@controlled_write
def preview_complete(data):
    data=A.payload(data,("key","modified","reason","request_id","action"));data["reason"]=plain(data.get("reason"));data["request_id"]=A.text(data.get("request_id"),80)
    action=data.get("action","complete")
    if action not in ("complete","cancel"):A.fail("接诊操作无效。")
    doc=checked(data["key"],"submit" if action=="complete" else "cancel");A.version(doc,data.get("modified"))
    if not public(doc)["can_complete" if action=="complete" else "can_cancel"]:A.fail("当前接诊状态或临床权限不允许此操作。",frappe.PermissionError)
    apt=A.checked("Patient Appointment",doc.appointment,"write") if doc.appointment else None
    from rehab.intake_review import completion
    checks, stamp = completion(doc) if action == "complete" else (None, None)
    token=frappe.generate_hash(length=40);frappe.cache.set_value("rehab_visit:"+token,dict(user=frappe.session.user,sid=frappe.session.sid,intent=data,action=action,appointment=str(apt.modified) if apt else None,chart_stamp=stamp),expires_in_sec=300)
    notice=("完成后接诊资料将按原生流程提交归档"+("，关联预约将结束。" if apt else "，原生复诊有效性按现有配置处理。")+"康复医嘱、评估和治疗仍各自按业务流程办理。") if action=="complete" else "作废将保留接诊历史，按原生流程恢复关联预约并处理复诊有效性；存在关联康复业务时禁止作废。"
    return A.no_store(dict(token=token,notice=notice,checks=checks))


@frappe.whitelist(allow_guest=True,methods=["POST"])
@atomic_task_action
@controlled_write
def confirm_complete(data):
    data=A.payload(data,("token","chart_checked"));value=cached(data);intent=value["intent"]
    action=value.get("action")
    if action not in ("complete","cancel"):A.fail("预览操作不一致。")
    previous=replay(intent)
    if previous:return previous
    initial=checked(intent["key"]);R.checked(initial.patient,lock=True);doc=checked(intent["key"],"submit" if action=="complete" else "cancel",True);A.version(doc,intent["modified"])
    if not public(doc)["can_complete" if action=="complete" else "can_cancel"]:A.fail("接诊状态或临床权限已变化，请重新核对。",frappe.PermissionError)
    apt=A.checked("Patient Appointment",doc.appointment,"write",True) if doc.appointment else None
    if (str(apt.modified) if apt else None)!=value["appointment"]:A.fail("关联预约已变化，请重新预览。")
    if action == "complete":
        from rehab.outpatient_queue import check_care
        check_care(doc, True)
        from rehab.intake_review import completion
        checks, stamp = completion(doc)
        if not value.get("chart_stamp") or stamp != value["chart_stamp"]:
            A.fail("病历或核对要求已变化，请重新预览完成接诊。")
        if checks["blocked"]:
            A.fail(checks["blocked"])
        if checks["ack_required"] and data.get("chart_checked") is not True:
            A.fail("请核对本次门诊病历并确认后再完成接诊。")
    with operation(doc,action):doc.submit() if action=="complete" else doc.cancel()
    reason = intent["reason"]
    if action == "complete" and checks["ack_required"]:
        reason += "（已人工核对本次病历，核对版本 " + stamp[:12] + "）"
    record(doc,intent["request_id"],action,digest(intent),reason,[])
    return A.no_store(dict(key="pe:"+doc.name,replayed=False))
