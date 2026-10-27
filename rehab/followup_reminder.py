"""Permission-scoped personal follow-up tasks and verified completion counts."""
import json
import frappe
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.followup_api import check_source
from rehab.followup_permissions import PLAN,TASK,source_fields_allowed
from rehab.followup_rules import ROLES,record_digest
from rehab.protocol_permissions import fields_allowed

RECORD='Rehab Followup Record'
LIMIT=12
MAX_TASKS=1000
TASK_FIELDS={'followup_plan','patient','company','inpatient_record','node_label','due_on','assigned_to','assigned_role','status','docstatus','task_snapshot','snapshot_digest'}
PLAN_FIELDS={'patient','company','department','inpatient_record','admitted_at','discharged_at','status','contact_allowed','contact_withdrawn_at','source_snapshot','source_digest'}
COMPLETION_FIELDS={'closed_at','completed_record'}
RECORD_FIELDS={'followup_plan','followup_task','patient','company','recorded_by','status','outcome','task_snapshot','record_json','submitted_at','content_digest'}

def unavailable():
    return dict(applicable=True,available=False,count=None,today_count=None,overdue_count=None,completed_today=None,rows=[],has_more=False)

def rows(filters,fields,order):
    values=frappe.get_list(TASK,filters=filters,fields=['name',*sorted(fields)],order_by=order,limit_page_length=MAX_TASKS+1)
    return None if len(values)>MAX_TASKS else values

def section(roles,now):
    actor=frappe.session.user;assignee_roles=sorted(set(ROLES).intersection(roles))
    if not assignee_roles:return dict(applicable=False,available=True,count=0,today_count=0,overdue_count=0,completed_today=0,rows=[],has_more=False)
    if (not source_fields_allowed() or not all(frappe.has_permission(dt,'read') for dt in (TASK,PLAN,'Patient','Company')) or
        not fields_allowed(TASK,TASK_FIELDS) or not fields_allowed(PLAN,PLAN_FIELDS) or not fields_allowed('Patient',{'patient_name'})):
        return unavailable()
    day=str(now.date());base={'assigned_to':actor,'assigned_role':['in',assignee_roles],'docstatus':0}
    pending=rows({**base,'status':'Pending'},TASK_FIELDS,'due_on asc,name asc')
    if pending is None:return unavailable()
    cache={}
    def source(task):
        name=task.followup_plan
        if name not in cache:
            if not _visible_link(PLAN,name):cache[name]=None
            else:
                plan=frappe.get_doc(PLAN,name);saved=list(getattr(frappe.local,'message_log',[]) or [])
                try:current=check_source(plan);valid=True
                except (frappe.PermissionError,frappe.ValidationError,ValueError,TypeError,KeyError):current=None;valid=False
                finally:frappe.local.message_log=saved
                cache[name]=(plan,valid,current)
        item=cache[name]
        if item is None:return None
        plan,valid,current=item
        if any(str(task.get(key) or '')!=str(plan.get(key) or '') for key in ('patient','company','inpatient_record')):
            return None
        return plan,valid,current
    visible=[]
    for row in pending:
        data=source(row)
        if not data:continue
        plan,valid,current=data
        if plan.status!='Active' or not plan.contact_allowed or plan.contact_withdrawn_at:continue
        doc=frappe.get_doc(TASK,row.name)
        if not frappe.has_permission(TASK,'read',doc=doc):continue
        try:valid=valid and digest(json.loads(row.task_snapshot))==row.snapshot_digest
        except (ValueError,TypeError):valid=False
        person=current['patient_name'] if valid and current else frappe.get_doc('Patient',row.patient).patient_name
        visible.append(dict(name=row.name,patient=row.patient,patient_name=person,company=row.company,node_label=row.node_label,
                            due_on=str(row.due_on),status=row.status,source_valid=bool(valid)))
    completed=None
    if fields_allowed(TASK,COMPLETION_FIELDS) and frappe.has_permission(RECORD,'read') and fields_allowed(RECORD,RECORD_FIELDS):
        bounds=[day+' 00:00:00',day+' 23:59:59.999999']
        done=rows({**base,'status':'Completed','closed_at':['between',bounds]},TASK_FIELDS|COMPLETION_FIELDS,'closed_at asc,name asc')
        if done is not None:
            completed=0
            for row in done:
                data=source(row)
                if not data:continue
                task=frappe.get_doc(TASK,row.name)
                if not frappe.has_permission(TASK,'read',doc=task):completed=None;break
                if not data[1] or not row.completed_record or not _visible_link(RECORD,row.completed_record):completed=None;break
                rec=frappe.get_doc(RECORD,row.completed_record)
                if (rec.status!='Submitted' or rec.outcome!='Completed' or rec.followup_task!=row.name or rec.recorded_by!=actor or
                    rec.content_digest!=record_digest(rec)):
                    completed=None;break
                completed+=1
    return dict(applicable=True,available=True,count=len(visible),today_count=sum(x['due_on']==day for x in visible),
                overdue_count=sum(x['due_on']<day for x in visible),completed_today=completed,
                rows=visible[:LIMIT],has_more=len(visible)>LIMIT)
