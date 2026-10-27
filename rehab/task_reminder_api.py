"""Current user's actionable tasks and same-day activity, under source permissions."""
import frappe
from frappe.utils import get_system_timezone, now_datetime
from rehab.assessment_rules import ACTIVE_STATES
from rehab.permissions import has_app_permission
from rehab.protocol_permissions import fields_allowed
from rehab.scheduling_rules import ACTIVE
from rehab.nursing_api import ACTIVE as NURSING_ACTIVE

SOURCES = {
    'assessments': dict(doctype='Rehab Assessment Task',
        fields=('patient','patient_name','company','assigned_to','assigned_role','stage','due_date','status','docstatus'),
        completion=('assigned_to','assigned_role','submitted_at','status','docstatus'), due='due_date', order='due_date asc,name asc'),
    'treatments': dict(doctype='Rehab Treatment Task',
        fields=('patient','patient_name','company','assigned_to','therapy_type','starts_at','ends_at','status','docstatus'),
        completion=('assigned_to','closed_at','status','docstatus'), due='starts_at', order='starts_at asc,name asc'),
    'nursing': dict(doctype='Rehab Nursing Task',
        fields=('patient','patient_name','company','assigned_to','therapy_type','due_at','requires_execution','status','docstatus'),
        completion=('completed_by','completed_at','requires_execution','status','docstatus'), due='due_at', order='due_at asc,name asc'),
}
LIMIT = 12

def query(doctype,filters,fields,active_nursing=False,**options):
    q=frappe.get_list(doctype,filters=filters,fields=fields,run=False,**options)
    if active_nursing:
        task=frappe.qb.DocType(doctype)
        # A verified check-only assignment is finished for the nurse even
        # though its durable status remains Verified.
        q=q.where((task.status!='Verified') | (task.requires_execution==1))
    return q.run(as_dict=True)

def count(doctype,filters,active_nursing=False):
    rows=query(doctype,filters,[{'COUNT':'name','as':'total'}],active_nursing,order_by=None,limit_page_length=0)
    return int(rows[0].total) if rows else 0

def section(kind, roles, now):
    spec=SOURCES[kind]; assessor_roles=sorted(roles.intersection({'Rehab Physician','Rehab Therapist','Rehab Nurse'}))
    applicable=bool(assessor_roles) if kind=='assessments' else ('Rehab Therapist' in roles if kind=='treatments' else 'Rehab Nurse' in roles)
    if not applicable:
        return dict(applicable=False,available=True,count=0,today_count=0,completed_today=0,rows=[],has_more=False)
    if (not frappe.has_permission(spec['doctype'],'read') or not fields_allowed(spec['doctype'],set(spec['fields'])) or
        not frappe.has_permission('Patient','read') or not fields_allowed('Patient',{'patient_name'})):
        return dict(applicable=True,available=False,count=None,today_count=None,completed_today=None,rows=[],has_more=False)
    actor=frappe.session.user;filters={'assigned_to':actor,'docstatus':0}
    if kind=='assessments':filters.update(status=['in',list(ACTIVE_STATES)],assigned_role=['in',assessor_roles])
    elif kind=='treatments':filters.update(status=['in',list(ACTIVE)])
    else:filters.update(status=['in',list(NURSING_ACTIVE)])
    day=str(now.date());bounds=[day+' 00:00:00',day+' 23:59:59.999999']
    today={**filters,spec['due']:day if kind=='assessments' else ['between',bounds]}
    # All counts and rows use get_list with the same task/patient/company hooks;
    # these are current permission-scoped observations, not a hospital census.
    rows=query(spec['doctype'],filters,['name',*spec['fields']],kind=='nursing',order_by=spec['order'],limit_page_length=LIMIT+1)
    completed=None
    if fields_allowed(spec['doctype'],set(spec['completion'])):
        if kind=='assessments':done={'assigned_to':actor,'assigned_role':['in',assessor_roles],'docstatus':1,'status':'Completed','submitted_at':['between',bounds]}
        elif kind=='treatments':done={'assigned_to':actor,'docstatus':0,'status':'Completed','closed_at':['between',bounds]}
        else:done={'completed_by':actor,'docstatus':0,'status':'Completed','requires_execution':1,'completed_at':['between',bounds]}
        completed=count(spec['doctype'],done)
    return dict(applicable=True,available=True,count=count(spec['doctype'],filters,kind=='nursing'),today_count=count(spec['doctype'],today,kind=='nursing'),completed_today=completed,
                rows=rows[:LIMIT],has_more=len(rows)>LIMIT)

@frappe.whitelist(methods=['POST'])
def get_my_tasks():
    if not has_app_permission():frappe.throw('当前账号没有康复任务访问权限。',frappe.PermissionError)
    from rehab.order_review_inbox import section as review_section
    from rehab.followup_reminder import section as followup_section
    roles=set(frappe.get_roles());now=now_datetime()
    return dict(reviews=review_section(roles,now),followups=followup_section(roles,now),assessments=section('assessments',roles,now),treatments=section('treatments',roles,now),nursing=section('nursing',roles,now),
                as_of=str(now),timezone=get_system_timezone(),external_notifications_sent=False)
