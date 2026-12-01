"""Current user's actionable tasks and same-day activity, under source permissions."""
from rehab.function_access import business_whitelist, business_functions
import frappe
from frappe.utils import get_system_timezone, now_datetime, cint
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

def unavailable(reason):
    return dict(applicable=True,available=False,reason=reason,count=None,today_count=None,completed_today=None,rows=[],has_more=False)

def section(kind, roles, now):
    spec=SOURCES[kind]; assessor_roles=sorted(roles.intersection({'Rehab Physician','Rehab Therapist','Rehab Nurse'}))
    applicable=bool(assessor_roles) if kind=='assessments' else ('Rehab Therapist' in roles if kind=='treatments' else 'Rehab Nurse' in roles)
    if not applicable:
        return dict(applicable=False,available=True,count=0,today_count=0,completed_today=0,rows=[],has_more=False)
    if (not all(frappe.has_permission(dt,'read') for dt in (spec['doctype'],'Patient','Company')) or
        not fields_allowed(spec['doctype'],set(spec['fields'])) or not fields_allowed('Patient',{'patient_name'})):
        return unavailable('当前账号不能完整读取任务、患者、机构或相关字段。')
    actor=frappe.session.user;filters={'assigned_to':actor,'docstatus':0}
    if kind=='assessments':filters.update(status=['in',list(ACTIVE_STATES)],assigned_role=['in',assessor_roles])
    elif kind=='treatments':filters.update(status=['in',list(ACTIVE)])
    else:filters.update(status=['in',list(NURSING_ACTIVE)])
    day=str(now.date());bounds=[day+' 00:00:00',day+' 23:59:59.999999']
    from rehab.activity_metrics import _visible_documents
    try:
        decisions={}
        tasks=_visible_documents(spec['doctype'],filters,decisions,order_by=spec['order'])
        if tasks is None:return unavailable('任务数量超过工作台完整统计范围，请到对应工作台核对。')
        # A verified check-only assignment is finished for the nurse even
        # though its durable status remains Verified.
        if kind=='nursing':tasks=[doc for doc in tasks if doc.status!='Verified' or cint(doc.requires_execution)==1]
        completed=None
        if fields_allowed(spec['doctype'],set(spec['completion'])):
            if kind=='assessments':done={'assigned_to':actor,'assigned_role':['in',assessor_roles],'docstatus':1,'status':'Completed','submitted_at':['between',bounds]}
            elif kind=='treatments':done={'assigned_to':actor,'docstatus':0,'status':'Completed','closed_at':['between',bounds]}
            else:done={'completed_by':actor,'docstatus':0,'status':'Completed','requires_execution':1,'completed_at':['between',bounds]}
            finished=_visible_documents(spec['doctype'],done,decisions,order_by='name asc')
            if finished is not None:completed=len(finished)
        names={};rows=[]
        for doc in tasks[:LIMIT]:
            if doc.patient not in names:names[doc.patient]=frappe.get_doc('Patient',doc.patient).get('patient_name')
            row={key:doc.get(key) for key in ('name',*spec['fields'])}
            row['patient_name']=names[doc.patient]
            rows.append(row)
        return dict(applicable=True,available=True,reason='',count=len(tasks),
                    today_count=sum(str(doc.get(spec['due']) or '')[:10]==day for doc in tasks),
                    completed_today=completed,rows=rows,has_more=len(tasks)>LIMIT)
    except (frappe.PermissionError,frappe.DoesNotExistError):
        return unavailable('当前账号不能完整读取任务、患者、机构或相关字段。')

@business_whitelist(methods=['POST'])
def get_my_tasks():
    if not has_app_permission():frappe.throw('当前账号没有康复任务访问权限。',frappe.PermissionError)
    from rehab.order_review_inbox import section as review_section
    from rehab.followup_reminder import section as followup_section
    from rehab.transfer_api import inbox as transfer_inbox
    from rehab.schedule_change_api import inbox as schedule_inbox
    roles=set(business_functions());now=now_datetime()
    return dict(schedule_changes=schedule_inbox(),transfers=transfer_inbox(),reviews=review_section(roles,now),followups=followup_section(roles,now),assessments=section('assessments',roles,now),treatments=section('treatments',roles,now),nursing=section('nursing',roles,now),
                as_of=str(now),timezone=get_system_timezone(),external_notifications_sent=False)
