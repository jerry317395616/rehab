"""Nursing assignment, local order verification, and scoped workload analytics."""
import csv
import io
import json
import re
from datetime import timedelta
import frappe
from frappe.utils import get_datetime, getdate, now_datetime
from rehab.assessment_api import _check_links, _query_for, _visible_link
from rehab.assessment_rules import digest, integer, validate_note
from rehab.care_catalog import check_version, require_access, rule
from rehab.care_rules import care_operation, csv_cell
from rehab.permissions import ROLES, is_manager
from rehab.scheduling_writes import controlled_write
from rehab.screening_api import atomic
from rehab.nursing_rules import DIMENSIONS, PERIODS, date_value, dimensions as validate_dimensions, period as validate_period

TASK="Rehab Nursing Task";EVENT="Rehab Nursing Event"
ACTIVE=("Assigned","Verified","Mismatch")
PUBLIC=("name","treatment_task","rehab_order","patient","patient_name","company","department","care_setting","therapy_type",
    "assigned_to","assigned_by","due_at","requires_execution","status","identity_checked","project_checked","frequency_checked",
    "checked_by","checked_at","check_note","his_check_status","completed_by","completed_at","close_reason","closed_by","closed_at","modified")


def can_assign():return is_manager() or "Rehab Physician" in frappe.get_roles()


def task_query(user=None):
    user=user or frappe.session.user
    if user=="Guest" or not (is_manager(user) or ROLES.intersection(frappe.get_roles(user))):return "1=0"
    try:
        result=[f"`tab{TASK}`.patient in ({_query_for('Patient',user)})",f"`tab{TASK}`.company in ({_query_for('Company',user)})"]
    except frappe.PermissionError:return "1=0"
    if not is_manager(user) and "Rehab Auditor" not in frappe.get_roles(user):
        actor=frappe.db.escape(user)
        result.append(f"(`tab{TASK}`.assigned_to={actor} or `tab{TASK}`.assigned_by={actor} or exists "
            f"(select 1 from `tabRehab Treatment Task` tt where tt.name=`tab{TASK}`.treatment_task and tt.assigned_to={actor}))")
    return " and ".join(result)


def task_permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    user=user or frappe.session.user
    if user=="Guest" or (ptype or permission_type or "read") not in ("read","select","report","print"):return False
    roles=set(frappe.get_roles(user))
    if not (is_manager(user) or roles.intersection(ROLES)):return False
    if not _visible_link("Patient",doc.patient,user) or not _visible_link("Company",doc.company,user):return False
    parent_assignee=frappe.db.get_value("Rehab Treatment Task",doc.treatment_task,"assigned_to")
    return is_manager(user) or "Rehab Auditor" in roles or user in (doc.assigned_to,doc.assigned_by,parent_assignee)


def event_query(user=None):return f"`tab{EVENT}`.nursing_task in ({_query_for(TASK,user or frappe.session.user)})"


def event_permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    if (ptype or permission_type or "read") not in ("read","select","report","print"):return False
    return task_permission(frappe.get_doc(TASK,doc.nursing_task),"read",user=user)


def read_task(name):
    require_access()
    if not isinstance(name,str) or not name or len(name)>140:frappe.throw("护理任务编号无效。")
    doc=frappe.get_doc(TASK,name);doc.check_permission("read")
    if not task_permission(doc,"read"):frappe.throw("您没有该护理任务的读取权限。",frappe.PermissionError)
    return doc


def public(doc):
    doc.apply_fieldlevel_read_permissions();value=doc.as_dict()
    return {key:value[key] for key in PUBLIC if key in value}


def snapshot(doc):return {key:str(doc.get(key)) if doc.get(key) is not None else "" for key in ("status","assigned_to","due_at","identity_checked","project_checked","frequency_checked","checked_by","checked_at","check_note","completed_by","completed_at")}


@atomic
def save(doc,action,before=None,reason=""):
    with care_operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
        frappe.get_doc({"doctype":EVENT,"nursing_task":doc.name,"action":action,"actor":frappe.session.user,
            "event_time":now_datetime(),"from_status":(before or {}).get("status",""),"to_status":doc.status,
            "reason":reason,"before_snapshot":json.dumps(before or {},ensure_ascii=False),
            "after_snapshot":json.dumps(snapshot(doc),ensure_ascii=False)}).insert(ignore_permissions=True)
    return public(doc)


@frappe.whitelist()
def get_options(treatment_task):
    require_access()
    from rehab.scheduling_api import _read
    parent=_read(treatment_task)
    if not can_assign():frappe.throw("仅康复医生和管理者可分派护理任务。",frappe.PermissionError)
    people=[]
    for row in frappe.get_all("User",filters={"enabled":1,"user_type":"System User"},fields=["name","full_name"],limit_page_length=5000):
        if "Rehab Nurse" in frappe.get_roles(row.name) and _visible_link("Patient",parent.patient,row.name) and _visible_link("Company",parent.company,row.name):people.append(row)
    return {"nurses":people}


@frappe.whitelist(methods=["POST"])
@controlled_write
def assign(treatment_task,assigned_to,requires_execution=1,request_id=None):
    require_access()
    if not can_assign():frappe.throw("仅康复医生和管理者可分派护理任务。",frappe.PermissionError)
    from rehab.scheduling_api import _read,_order,_lock_people
    original=_read(treatment_task);order=_order(original.rehab_order,lock=True,planning=True)
    _lock_people(order.patient,[original.assigned_to,assigned_to])
    parent=frappe.get_doc("Rehab Treatment Task",original.name,for_update=True)
    if parent.status not in ("Scheduled","Accepted"):frappe.throw("只能为未关闭治疗任务分派护理。")
    if requires_execution not in (0,1,"0","1",False,True):frappe.throw("护理执行选项无效。")
    if not isinstance(request_id,str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}",request_id):frappe.throw("护理派工请求编号无效。")
    key=digest([frappe.session.user,request_id]);payload=digest([parent.name,assigned_to,int(requires_execution)])
    existing=frappe.db.sql(f"select name,request_payload_digest from `tab{TASK}` where request_key=%s for update",(key,),as_dict=True)
    if existing:
        if existing[0].request_payload_digest!=payload:frappe.throw("请求编号已用于不同派工内容。")
        return {"task":public(read_task(existing[0].name)),"reused":True}
    account=frappe.db.get_value("User",assigned_to,["enabled","user_type"],as_dict=True)
    if not account or not account.enabled or account.user_type!="System User" or "Rehab Nurse" not in frappe.get_roles(assigned_to):
        frappe.throw("请选择启用且具有康复护士角色的系统账号。")
    _check_links(parent.patient,parent.company,assigned_to)
    if frappe.db.sql(f"select name from `tab{TASK}` where treatment_task=%s and status in ('Assigned','Verified','Mismatch','Completed') for update",(parent.name,)):
        frappe.throw("该治疗任务已有有效护理任务，请先处理原任务。")
    doc=frappe.get_doc({"doctype":TASK,"treatment_task":parent.name,"rehab_order":order.name,
        "patient":parent.patient,"patient_name":parent.patient_name,"company":parent.company,"department":parent.department,
        "care_setting":order.care_setting,"therapy_type":parent.therapy_type,"assigned_to":assigned_to,"assigned_by":frappe.session.user,
        "due_at":parent.starts_at,"requires_execution":int(requires_execution),"status":"Assigned","his_check_status":"Not Connected",
        "request_key":key,"request_payload_digest":payload})
    return {"task":save(doc,"nursing_assign"),"reused":False}


@frappe.whitelist()
def get_board(date=None,status=None,patient=None,page=1,end_date=None,company=None,department=None,therapy_type=None,assigned_to=None,care_setting=None,search=""):
    require_access();page=rule(integer,page,"页码")
    if page<1 or page>10000:frappe.throw("页码须为 1 至 10000。")
    from rehab.nursing_queries import scoped_filters,date_filters,search_filters
    filters=scoped_filters(patient,company,department,therapy_type,assigned_to,care_setting)
    filters+=date_filters("due_at",date,end_date or date)
    if status:
        if status not in (*ACTIVE,"Completed","Not Completed","Cancelled"):frappe.throw("护理状态无效。")
        filters.append(["status","=",status])
    alternatives=search_filters(TASK,search)
    rows=frappe.get_list(TASK,filters=filters,or_filters=alternatives,fields=list(PUBLIC),order_by="due_at asc,name asc",limit_start=(page-1)*30,limit_page_length=30)
    counts=frappe.get_list(TASK,filters=filters,or_filters=alternatives,fields=[{"COUNT":"name","as":"total"}],order_by=None)
    total=int(counts[0].total) if counts else 0
    return {"tasks":rows,"total":total,"page":page,"has_more":page*30<total,"can_assign":can_assign()}


@frappe.whitelist()
def get_task(name):
    doc=read_task(name)
    own=doc.assigned_to==frappe.session.user and "Rehab Nurse" in frappe.get_roles()
    return {"task":public(doc),"events":frappe.get_list(EVENT,filters={"nursing_task":doc.name},
        fields=["action","actor","event_time","from_status","to_status","reason","before_snapshot","after_snapshot"],order_by="creation asc,name asc",limit_page_length=200),
        "capabilities":{"can_verify":own and doc.status in ACTIVE,"can_record":own and doc.status=="Verified" and bool(doc.requires_execution),
            "can_not_complete":own and doc.status in ACTIVE,"can_cancel":can_assign() and doc.status in ACTIVE}}


def locked(name,expected_modified):
    original=read_task(name)
    from rehab.scheduling_api import _order,_lock_people
    _order(original.rehab_order,lock=True)
    _lock_people(original.patient,[original.assigned_to])
    doc=frappe.get_doc(TASK,name,for_update=True);check_version(doc,expected_modified)
    return doc


@frappe.whitelist(methods=["POST"])
@controlled_write
def verify(name,expected_modified,identity_checked,project_checked,frequency_checked,note=""):
    doc=locked(name,expected_modified)
    if doc.assigned_to!=frappe.session.user or "Rehab Nurse" not in frappe.get_roles():frappe.throw("仅指定护士可核对。",frappe.PermissionError)
    if doc.status not in ACTIVE:frappe.throw("该护理任务已关闭。")
    parent=frappe.get_doc("Rehab Treatment Task",doc.treatment_task)
    if parent.status not in ("Scheduled","Accepted"):frappe.throw("关联治疗任务已关闭，不能继续核对。")
    flags=[]
    for value in (identity_checked,project_checked,frequency_checked):
        if value not in (0,1,"0","1",False,True):frappe.throw("每项核对须明确选择一致或不一致。")
        flags.append(int(value))
    mismatch=not all(flags);note=rule(validate_note,note or "","核对说明",required=mismatch,maximum=2000)
    before=snapshot(doc)
    doc.identity_checked,doc.project_checked,doc.frequency_checked=flags
    doc.status="Mismatch" if mismatch else "Verified";doc.checked_by=frappe.session.user;doc.checked_at=now_datetime();doc.check_note=note
    return {"task":save(doc,"nursing_verify",before,note),"his_connected":False}


@frappe.whitelist(methods=["POST"])
@controlled_write
def close_task(name,expected_modified,action,reason):
    doc=locked(name,expected_modified)
    if action not in ("cancel","not_completed"):frappe.throw("无效的护理关闭操作。")
    if (action=="cancel" and not can_assign()) or (action=="not_completed" and (doc.assigned_to!=frappe.session.user or "Rehab Nurse" not in frappe.get_roles())):
        frappe.throw("当前账号不能执行该护理操作。",frappe.PermissionError)
    if doc.status not in ACTIVE:frappe.throw("该护理任务已关闭。")
    if frappe.db.sql("select name from `tabRehab Clinical Record` where nursing_task=%s and status in ('Draft','Submitted') limit 1 for update",(doc.name,)):
        frappe.throw("护理已有执行记录，请先处理记录，不能直接关闭任务。")
    reason=rule(validate_note,reason,"关闭原因",required=True,maximum=2000);before=snapshot(doc)
    doc.status="Cancelled" if action=="cancel" else "Not Completed";doc.close_reason=reason;doc.closed_by=frappe.session.user;doc.closed_at=now_datetime()
    return {"task":save(doc,"nursing_"+action,before,reason)}


def assert_ready(treatment_task,completing=False):
    rows=frappe.db.sql(f"select status,requires_execution from `tab{TASK}` where treatment_task=%s and status!='Cancelled' "
        "order by creation desc,name desc limit 1 for update",(treatment_task,),as_dict=True)
    for row in rows:
        if row.status not in ("Verified","Completed") or (completing and row.requires_execution and row.status!="Completed"):
            frappe.throw("该治疗任务的护理核对或护理执行尚未完成，请先处理护理任务。")


def reset_after_replanning(treatment_task,reason):
    for row in frappe.get_all(TASK,filters={"treatment_task":treatment_task.name,"status":["in",ACTIVE]},pluck="name",limit_page_length=0):
        doc=frappe.get_doc(TASK,row,for_update=True);before=snapshot(doc)
        doc.status="Assigned";doc.due_at=treatment_task.starts_at
        doc.identity_checked=0;doc.project_checked=0;doc.frequency_checked=0;doc.checked_by=None;doc.checked_at=None;doc.check_note=None
        save(doc,"nursing_reset",before,reason)


def close_with_treatment(treatment_task,reason):
    for name in frappe.get_all(TASK,filters={"treatment_task":treatment_task.name,"status":["in",ACTIVE]},pluck="name",limit_page_length=0):
        doc=frappe.get_doc(TASK,name,for_update=True);before=snapshot(doc)
        doc.status="Cancelled";doc.close_reason=reason;doc.closed_by=frappe.session.user;doc.closed_at=now_datetime()
        save(doc,"nursing_cancel",before,reason)


@frappe.whitelist()
def get_workload(start_date,end_date,period="day",dimensions=None,company=None,department=None,therapy_type=None,staff=None,care_setting=None):
    require_access();start=rule(date_value,start_date,"统计开始日期",required=True);end=rule(date_value,end_date,"统计结束日期",required=True)
    if end<start or (end-start).days+1>366:frappe.throw("请选择不超过 366 天的有效统计范围。")
    period=rule(validate_period,period);dimensions=rule(validate_dimensions,dimensions)
    from rehab.nursing_queries import scoped_filters
    criteria=scoped_filters(company=company,department=department,therapy_type=therapy_type,care_setting=care_setting)
    if staff:criteria.append(["completed_by","=",rule(validate_note,staff,"实际执行人",required=True,maximum=140)])
    fields=["name","completed_at",*[DIMENSIONS[k] for k in dimensions]]
    filters={"status":"Completed","completed_at":[">=",str(start)+" 00:00:00"]}
    query=frappe.get_list(TASK,filters=[*[[k,*v] if isinstance(v,list) else [k,"=",v] for k,v in filters.items()],
        ["completed_at","<",str(end+timedelta(days=1))+" 00:00:00"],*criteria],fields=fields,limit_page_length=0,run=False,order_by=None)
    group_fields=[DIMENSIONS[k] for k in dimensions]
    # Every identifier/format is from the above closed whitelists. The inner
    # query is generated by Frappe and retains role and User Permission filters.
    columns=",".join("`"+value+"`" for value in group_fields)
    sql="select date_format(completed_at,"+frappe.db.escape(PERIODS[period])+ ") as period,"+columns+",count(*) as completed from ("+query.get_sql()+") scoped "
    sql+="group by period,"+columns+" order by period,"+columns+" limit 2001"
    rows=frappe.db.sql(sql,as_dict=True)
    if len(rows)>2000:frappe.throw("统计结果超过 2000 组，请缩小日期范围或统计维度。")
    return {"rows":rows,"dimensions":dimensions,"fields":group_fields,"period":period,
        "total_completed":sum(int(row.completed) for row in rows),"basis":"仅统计已完成的实际护理执行；不包含仅本地核对、草稿及未完成任务。"}


@frappe.whitelist(methods=["POST"])
def export_workload(start_date,end_date,period="day",dimensions=None,company=None,department=None,therapy_type=None,staff=None,care_setting=None):
    report=get_workload(start_date,end_date,period,dimensions,company,department,therapy_type,staff,care_setting)
    labels={"completed_by":"实际执行人","therapy_type":"治疗项目","department":"科室","company":"机构","care_setting":"诊疗场景"}
    stream=io.StringIO();writer=csv.writer(stream)
    writer.writerow(["周期",*[labels[k] for k in report['fields']],"已完成护理次数"])
    names={}
    for row in report['rows']:
        actor=row.get('completed_by')
        if actor and actor not in names:
            label=frappe.db.get_value('User',actor,'full_name') or ''
            names[actor]=label if label and '@' not in label else '未设置姓名'
        writer.writerow([csv_cell(names.get(row.get(k),'未设置姓名') if k=='completed_by' else row.get(k)) for k in ("period",*report['fields'],"completed")])
    frappe.response['type']='download';frappe.response['filename']='rehab-nursing-workload.csv'
    frappe.response['filecontent']='\ufeff'+stream.getvalue();frappe.response['content_type']='text/csv; charset=utf-8'
