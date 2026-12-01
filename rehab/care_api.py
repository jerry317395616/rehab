"""Clinical execution forms with immutable snapshots and existing order authorization."""
from rehab.function_access import business_whitelist, business_functions
import json
from datetime import timedelta
import frappe
from frappe.utils import get_datetime, now_datetime, sanitize_html
from rehab.assessment_api import _query_for, _visible_link
from rehab.assessment_rules import digest, integer, validate_note
from rehab.care_catalog import check_version, effective_template, require_access, requires_tcm_record, rule
from rehab.care_rules import care_operation, normalize_answers, parse_object, record_digest
from rehab.eligibility import assert_authorized_order
from rehab.permissions import is_manager
from rehab.scheduling_writes import controlled_write,atomic_task_action
from rehab.screening_api import atomic

RECORD="Rehab Clinical Record"
FIELDS=("name","treatment_task","nursing_task","rehab_order","patient","patient_name","company","department","care_setting",
    "care_course","course_session_index","record_schema",
    "therapy_type","kind","template","recorded_by","status","actual_start","actual_end","outcome","adverse_event","adverse_notes",
    "submitted_at","signature_status","cancel_reason","cancelled_by","cancelled_at","modified")


def record_query(user=None):
    user=user or frappe.session.user
    if user=="Guest":return "1=0"
    try:
        treatment=_query_for("Rehab Treatment Task",user);nursing=_query_for("Rehab Nursing Task",user)
        patient=_query_for("Patient",user);company=_query_for("Company",user)
    except frappe.PermissionError:return "1=0"
    table=f"`tab{RECORD}`"
    return (f"{table}.patient in ({patient}) and {table}.company in ({company}) and "
        f"(({table}.kind='TCM' and {table}.treatment_task in ({treatment})) or "
        f"({table}.kind='Nursing' and {table}.nursing_task in ({nursing})))")


def record_permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if user=="Guest" or (ptype or permission_type or "read") not in ("read","select","print","report"):return False
    if not _visible_link("Patient",doc.patient,user) or not _visible_link("Company",doc.company,user):return False
    if doc.kind=="Nursing":
        from rehab.nursing_api import task_permission
        return task_permission(frappe.get_doc("Rehab Nursing Task",doc.nursing_task),"read",user=user)
    from rehab.scheduling_api import task_permission
    return task_permission(frappe.get_doc("Rehab Treatment Task",doc.treatment_task),"read",user=user)


def read_record(name):
    require_access()
    if not isinstance(name,str) or not name or len(name)>140:frappe.throw("临床记录编号无效。")
    doc=frappe.get_doc(RECORD,name);doc.check_permission("read")
    if not record_permission(doc,"read"):frappe.throw("无权查看该执行记录。",frappe.PermissionError)
    return doc


def result(doc):
    from rehab.project_tcm import snapshot_label
    doc.apply_fieldlevel_read_permissions();data=doc.as_dict()
    fields={key:data[key] for key in FIELDS if key in data}
    schema=json.loads(doc.schema_snapshot)
    return {"record":fields,"schema":schema,"tcm":snapshot_label(schema, doc.company),"answers":json.loads(doc.answers_json or "{}"),
        "points":json.loads(doc.point_snapshots or "{}"),"capabilities":{
            "can_edit":doc.status=="Draft" and doc.recorded_by==frappe.session.user,
            "can_cancel":doc.status=="Draft" and (doc.recorded_by==frappe.session.user or is_manager())}}


def _parents(treatment_task,nursing_task=None,lock=False):
    from rehab.scheduling_api import _read,_order,_lock_people
    parent=_read(treatment_task)
    nursing=None
    if nursing_task:
        from rehab.nursing_api import read_task
        nursing=read_task(nursing_task)
        if nursing.treatment_task!=parent.name:frappe.throw("护理任务与治疗任务不一致。")
    order=_order(parent.rehab_order,lock=lock)
    if lock:
        people=[parent.assigned_to]+([nursing.assigned_to] if nursing else [])
        _lock_people(parent.patient,people)
        parent=frappe.get_doc("Rehab Treatment Task",parent.name,for_update=True)
        if nursing:nursing=frappe.get_doc("Rehab Nursing Task",nursing.name,for_update=True)
    return parent,nursing,order


def _execution_access(parent,nursing,order):
    expected=nursing.assigned_to if nursing else parent.assigned_to
    role="Rehab Nurse" if nursing else "Rehab Therapist"
    if expected!=frappe.session.user or role not in business_functions():frappe.throw("仅指定执行人可填写临床执行记录。",frappe.PermissionError)
    if parent.status!="Accepted":frappe.throw("请先完成治疗任务接单，再填写实际执行记录。")
    if not nursing:
        from rehab.execution_api import require_run
        require_run(parent)
    if nursing and (nursing.status!="Verified" or not nursing.requires_execution):frappe.throw("护理须先核对一致，并配置为需要实际执行。")
    assert_authorized_order(order.name,patient=parent.patient,therapy_type=parent.therapy_type,company=parent.company)
    from rehab.nursing_api import assert_ready
    assert_ready(parent.name)
    from rehab.insurance_reservation import assert_task
    assert_task(parent)


@business_whitelist()
def get_task_context(treatment_task):
    require_access()
    from rehab.scheduling_api import _read
    parent=_read(treatment_task)
    forms=[]
    for kind in ("TCM","Nursing"):
        template=effective_template(parent.company,parent.therapy_type,kind)
        if template:
            category_name=frappe.db.get_value("Rehab TCM Category",template.category,"category_name") if template.category else None
            forms.append({"kind":kind,"template":template.name,"title":template.template_title,"revision":template.revision,
                "category":template.category,"category_name":category_name})
    records=frappe.get_list(RECORD,filters={"treatment_task":parent.name},fields=list(FIELDS),order_by="creation desc",limit_page_length=100)
    nursing=frappe.get_list("Rehab Nursing Task",filters={"treatment_task":parent.name},
        fields=["name","assigned_to","status","requires_execution","due_at"],order_by="creation desc",limit_page_length=100)
    return {"task":{key:parent.get(key) for key in ("name","patient","patient_name","company","therapy_type","status","assigned_to","rehab_order")},
        "forms":forms,"records":records,"nursing_tasks":nursing,"his_connected":False,"ca_connected":False}


@business_whitelist()
def get_record(name):return result(read_record(name))


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def create_record(treatment_task,nursing_task=None):
    require_access();parent,nursing,order=_parents(treatment_task,nursing_task,lock=True)
    _execution_access(parent,nursing,order)
    from rehab.treatment_hold_api import assert_allowed, assert_replanned
    assert_allowed(order, parent.assigned_to, parent.name)
    assert_replanned(order, parent)
    kind="Nursing" if nursing else "TCM"
    if not nursing:
        from rehab.equipment_availability import assert_task_equipment
        assert_task_equipment(parent)
    predicate="nursing_task=%s" if nursing else "treatment_task=%s and kind='TCM'"
    existing=frappe.db.sql(f"select name from `tab{RECORD}` where "+predicate+" and status in ('Draft','Submitted') limit 1 for update",
        (nursing.name if nursing else parent.name,),as_dict=True)
    if existing:return {**result(read_record(existing[0].name)),"reused":True}
    frappe.db.sql("select name from `tabTherapy Type` where name=%s for update",(parent.therapy_type,))
    template=effective_template(parent.company,parent.therapy_type,kind,required=True,lock=True)
    schema=json.loads(template.schema_json)
    if digest(schema)!=template.schema_digest:frappe.throw("临床表单版本校验失败。")
    answers=rule(normalize_answers,schema,{})
    course=None
    if not nursing:
        from rehab.course_api import assert_task_gate
        course=assert_task_gate(parent,reserve=True)
    doc=frappe.get_doc({"doctype":RECORD,"treatment_task":parent.name,"nursing_task":nursing.name if nursing else None,
        "rehab_order":order.name,"patient":parent.patient,"patient_name":parent.patient_name,"company":parent.company,
        "department":parent.department,"care_setting":order.care_setting,"therapy_type":parent.therapy_type,
        "kind":kind,"template":template.name,"recorded_by":frappe.session.user,"status":"Draft",
        "schema_snapshot":template.schema_json,"template_digest":template.schema_digest,
        "answers_json":json.dumps(answers,ensure_ascii=False,sort_keys=True),"point_snapshots":"{}","signature_status":"Not Connected",
        "record_schema":"clinical-record-v2","care_course":course['course'] if course else None,
        "course_session_index":course['session_index'] if course else None})
    if not nursing:
        from rehab.execution_api import require_run
        execution=require_run(parent)
        if execution:doc.actual_start=execution.actual_start;doc.actual_end=execution.actual_end
    with care_operation("record_create"):doc.insert(ignore_permissions=True)
    return {**result(doc),"reused":False}


def _point_snapshots(schema,answers,company):
    names=sorted({name for field in schema["fields"] if field["type"]=="Acupoints" for name in (answers.get(field["key"]) or [])})
    snapshots={}
    for name in names:
        point=frappe.get_doc("Rehab Acupoint",name,for_update=True);point.check_permission("read")
        if not point.enabled or point.company!=company or point.entry_kind=="Meridian":frappe.throw("请选择同机构已核验的体穴或耳穴词条。")
        snapshots[name]={key:point.get(key) for key in ("entry_name","standard_code","entry_kind","meridian","source_reference","source_version","reviewed_by","reviewed_at")}
        snapshots[name]['reviewed_at']=str(snapshots[name]['reviewed_at'] or "")
    return snapshots


def _prepare_record_update(name,expected_modified,answers,outcome,adverse_event,adverse_notes,actual_start,actual_end,submit=False):
    original=read_record(name);parent,nursing,order=_parents(original.treatment_task,original.nursing_task,lock=True)
    _execution_access(parent,nursing,order)
    if submit:
        from rehab.treatment_hold_api import assert_allowed
        assert_allowed(order, parent.assigned_to, parent.name)
    doc=frappe.get_doc(RECORD,name,for_update=True);check_version(doc,expected_modified)
    if doc.status!="Draft" or doc.docstatus or doc.recorded_by!=frappe.session.user:frappe.throw("该记录不能继续填写。",frappe.PermissionError)
    template=frappe.get_doc("Rehab Clinical Template",doc.template,for_update=True)
    if template.status not in ("Published","Superseded"):frappe.throw("原表单已撤回，请联系临床审核人员处理。")
    schema=json.loads(doc.schema_snapshot)
    if digest(schema)!=doc.template_digest or doc.template_digest!=template.schema_digest:frappe.throw("表单版本快照校验失败。")
    normalized=rule(normalize_answers,schema,rule(parse_object,answers),complete=submit)
    outcome=sanitize_html(rule(validate_note,outcome or "","本次疗效与执行结论",required=submit,maximum=4000))
    if adverse_event not in (None,"","No","Yes"):frappe.throw("请明确选择是否发生不良事件。")
    if submit and adverse_event not in ("No","Yes"):frappe.throw("提交前须明确是否发生不良事件。")
    adverse_notes=sanitize_html(rule(validate_note,adverse_notes or "","不良事件经过与处置",required=submit and adverse_event=="Yes",maximum=4000))
    start=rule(get_datetime,actual_start) if actual_start else None
    end=rule(get_datetime,actual_end) if actual_end else None
    if any(value is not None and value.tzinfo is not None for value in (start,end)):
        frappe.throw("请使用站点本地时间填写实际执行起止，不包含时区偏移。")
    if submit and (not start or not end):frappe.throw("提交前请填写实际开始和结束时间。")
    if not nursing:
        from rehab.execution_api import require_run
        require_run(parent,ended=submit,start=start,end=end)
    if start and (start<get_datetime(parent.starts_at) or start>get_datetime(parent.ends_at)):frappe.throw("实际开始时间须在排定时段内。")
    if end and (end>get_datetime(parent.ends_at) or end<get_datetime(parent.starts_at) or end>now_datetime()):frappe.throw("实际结束时间须在排定时段内，且不能晚于当前时间。")
    if start and end and end<=start:frappe.throw("实际结束时间须晚于开始时间。")
    if submit:
        from rehab.treatment_hold_api import assert_interval
        assert_interval(order, parent.assigned_to, parent.name, start, end)
    if start and (not parent.accepted_at or start<get_datetime(parent.accepted_at)):frappe.throw('实际专项或护理开始不能早于本任务接单时间。')
    if not nursing:
        from rehab.equipment_availability import assert_task_equipment
        assert_task_equipment(parent,start,end)
        if start and end:
            from rehab.prescription_policy import assert_clinical_record
            assert_clinical_record(parent,start,end)
    if start:
        from rehab.eligibility import execution_time_error
        error=execution_time_error(order,start)
        if error:frappe.throw(error)
    if doc.get('record_schema'):
        from rehab.course_api import assert_task_gate
        assert_task_gate(parent,actual_start=start,record=doc if doc.kind=='TCM' else None)
    doc.answers_json=json.dumps(normalized,ensure_ascii=False,sort_keys=True)
    doc.point_snapshots=json.dumps(_point_snapshots(schema,normalized,doc.company),ensure_ascii=False,sort_keys=True)
    doc.outcome=outcome;doc.adverse_event=adverse_event or None;doc.adverse_notes=adverse_notes
    doc.actual_start=start;doc.actual_end=end
    if submit:doc.status="Submitted";doc.docstatus=1;doc.submitted_at=now_datetime();doc.content_digest=record_digest(doc)
    return doc,nursing


@atomic
def _update_record(name,expected_modified,answers,outcome,adverse_event,adverse_notes,actual_start,actual_end,submit=False):
    from rehab.insurance_action_gate import transaction
    with transaction():
        doc,nursing=_prepare_record_update(name,expected_modified,answers,outcome,adverse_event,adverse_notes,actual_start,actual_end,submit)
        return _save_record_update(doc,nursing,submit)


def _save_record_update(doc,nursing,submit):
    with care_operation("record_submit" if submit else "record_save"):
        if submit:
            doc.flags.ignore_permissions=True;doc.submit()
        else:doc.save(ignore_permissions=True)
    if submit and nursing:
        from rehab.nursing_api import save,snapshot
        before=snapshot(nursing);nursing.status="Completed";nursing.completed_by=frappe.session.user;nursing.completed_at=doc.actual_end
        from rehab.insurance_action_gate import nursing_execution
        with nursing_execution(doc,nursing):save(nursing,"nursing_execute",before,"护理执行记录已提交："+doc.name)
    return result(doc)


@business_whitelist(methods=["POST"])
@controlled_write
def save_record(name,expected_modified,answers,outcome="",adverse_event=None,adverse_notes="",actual_start=None,actual_end=None):
    return _update_record(name,expected_modified,answers,outcome,adverse_event,adverse_notes,actual_start,actual_end)


@business_whitelist(methods=["POST"])
@controlled_write
def submit_record(name,expected_modified,answers,outcome,adverse_event,adverse_notes="",actual_start=None,actual_end=None):
    return _update_record(name,expected_modified,answers,outcome,adverse_event,adverse_notes,actual_start,actual_end,submit=True)


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def cancel_record(name,expected_modified,reason):
    original=read_record(name)
    if original.recorded_by!=frappe.session.user and not is_manager():frappe.throw("仅记录人或管理者可取消未提交草稿。",frappe.PermissionError)
    _parents(original.treatment_task,original.nursing_task,lock=True)
    doc=frappe.get_doc(RECORD,name,for_update=True);check_version(doc,expected_modified)
    if doc.status!="Draft" or doc.docstatus:frappe.throw("仅未提交草稿可以取消。")
    reason=rule(validate_note,reason,"取消草稿原因",required=True,maximum=2000)
    with care_operation("record_cancel"):
        doc.status="Cancelled";doc.cancel_reason=reason;doc.cancelled_by=frappe.session.user;doc.cancelled_at=now_datetime();doc.save(ignore_permissions=True)
    from rehab.course_api import release_cancelled_record
    release_cancelled_record(doc)
    return result(doc)


def assert_task_change_allowed(task,action):
    if action in ("reschedule","transfer"):
        if frappe.db.sql(f"select name from `tab{RECORD}` where treatment_task=%s and status in ('Draft','Submitted') limit 1 for update",(task.name,)):
            frappe.throw("已有临床执行记录，不能改期或转派；请先按临床流程处理记录。")
    elif action in ("cancel","not_completed"):
        if frappe.db.sql(f"select name from `tab{RECORD}` where treatment_task=%s and (status='Draft' or (kind='TCM' and status='Submitted')) limit 1 for update",(task.name,)):
            frappe.throw("已有执行草稿或已归档中医治疗记录，不能直接标记未完成或取消。")


def assert_clinical_completion(task):
    from rehab.nursing_api import assert_ready
    assert_ready(task.name,completing=True)
    if requires_tcm_record(task.company,task.therapy_type):
        rows=frappe.db.sql(f"select name from `tab{RECORD}` where treatment_task=%s and kind='TCM' and status='Submitted' and docstatus=1 limit 1 for update",(task.name,),as_dict=True)
        if not rows:frappe.throw("中医治疗任务须先提交专项治疗记录与疗效结论。")
        record=frappe.get_doc(RECORD,rows[0].name,for_update=True)
        if frappe.db.get_value("Rehab Clinical Template",record.template,"status")=="Withdrawn":
            frappe.throw("执行记录对应表单已撤回，请由临床审核人员处理后再完成任务。")
        if record.content_digest!=record_digest(record):frappe.throw("归档执行记录摘要校验失败。")
        from rehab.course_api import assert_task_gate
        assert_task_gate(task,actual_start=record.actual_start,record=record)
        return record


def validate_native_clinical_form(doc,method=None):
    if doc.docstatus==1 and method!="before_submit" and not doc.is_new():return
    if not requires_tcm_record(doc.company,doc.therapy_type):return
    if not doc.start_date or doc.start_time in (None,""):frappe.throw("中医治疗须填写明确的执行时间。")
    start=get_datetime(str(doc.start_date)+" "+str(doc.start_time))
    rows=frappe.get_all("Rehab Treatment Task",filters={"rehab_order":doc.get("rehab_order"),"patient":doc.patient,
        "company":doc.company,"therapy_type":doc.therapy_type,"status":"Accepted","starts_at":["<=",start],"ends_at":[">",start]},pluck="name",limit_page_length=2)
    if len(rows)!=1:frappe.throw("中医治疗须从已接单的康复排程任务进入，并先完成专项执行记录。")
    task=frappe.get_doc("Rehab Treatment Task",rows[0]);record=assert_clinical_completion(task)
    if record and record.get('record_schema'):
        end=start+timedelta(minutes=float(doc.duration or 0))
        if start!=get_datetime(record.actual_start) or end!=get_datetime(record.actual_end):
            frappe.throw('原生治疗记录的实际起止须与本次已归档专项执行记录一致。')
        from rehab.course_api import assert_task_gate
        assert_task_gate(task,actual_start=start,record=record)
