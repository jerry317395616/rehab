"""Small own-patient views through the hospital issuer's current native scopes."""
from datetime import timedelta
import frappe
from frappe.utils import today,getdate,get_datetime,now_datetime,get_system_timezone
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_api import as_user,deny

MAX_CANDIDATES=3000

SOURCES={
 'plans':dict(dt='Rehab Order',fields=['name','patient','company','therapy_type','sessions_planned','start_date','end_date','frequency','clinical_department','status','reviewed_at'],order='start_date desc,name desc',filters={'status':['in',['Awaiting Signature','Authorized','Cancelled']],'reviewed_at':['is','set']}),
 'treatments':dict(dt='Rehab Treatment Task',fields=['name','patient','company','rehab_order','therapy_type','starts_at','ends_at','status','room','assigned_to','therapy_session'],order='starts_at desc,name desc',filters={}),
 'assessments':dict(dt='Rehab Assessment Task',fields=['name','patient','company','template_name_snapshot','assessment_template','stage','due_date','status','submitted_at','docstatus','total_score'],order='due_date desc,name desc',filters={'docstatus':['!=',2]}),
 'followups':dict(dt='Rehab Followup Task',fields=['name','patient','company','followup_plan','node_label','due_on','status'],order='due_on desc,name desc',filters={}),
 'history':dict(dt='Therapy Session',fields=['name','patient','company','therapy_type','start_date','start_time','duration','docstatus'],order='start_date desc,start_time desc,name desc',filters={'docstatus':1}),
}
OUTPUT={
 'plans':['name','therapy_type','sessions_planned','start_date','end_date','frequency','clinical_department','status'],
 'treatments':['name','therapy_type','starts_at','ends_at','status'],
 'assessments':['name','template_name_snapshot','stage','due_date','status','submitted_at','total_score'],
 'followups':['name','node_label','due_on','status'],
 'history':['name','therapy_type','start_date','start_time','duration'],
}

def available(grant,kind):
    source=SOURCES[kind]
    if not frappe.has_permission(source['dt'],'read',user=grant.granted_by) or not fields_allowed(source['dt'],set(source['fields']),grant.granted_by):return False
    if kind=='treatments' and not fields_allowed('Rehab Order',{'patient','company','status','therapy_type','reviewed_at'},grant.granted_by):return False
    if kind=='assessments':
        from rehab.quality_case_sources import assessment_allowed
        if not assessment_allowed(grant.granted_by):return False
    return True

def source_filters(grant,kind):
    filters=dict(SOURCES[kind]['filters'],patient=grant.patient,company=grant.company)
    if kind=='treatments':
        # Only clinically reviewed plans in the patient's authorized scope may
        # supply copied treatment arrangements. Generic list query permissions
        # alone do not cover document-level has_permission hooks.
        plans=frappe.get_list('Rehab Order',filters={**SOURCES['plans']['filters'],'patient':grant.patient,'company':grant.company},pluck='name',limit_page_length=MAX_CANDIDATES+1)
        if len(plans)>MAX_CANDIDATES:frappe.throw('本人计划来源超过完整核验上限，请联系医院核对档案范围。')
        parents=[name for name in plans if _visible_link('Rehab Order',name,grant.granted_by)]
        filters['rehab_order']=['in',parents or ['__no_current_parent__']]
    return filters


def visible_source(grant,kind,row):
    # get_list already applies query/User Permissions. The per-document hook is
    # an additional independent check and the live patient/company must agree.
    doc=frappe.get_doc(SOURCES[kind]['dt'],row.name)
    return bool(doc.has_permission('read',user=grant.granted_by) and doc.get('patient')==grant.patient and doc.get('company')==grant.company)


def project(grant,kind,row):
    if not visible_source(grant,kind,row):return None
    out={key:row.get(key) for key in OUTPUT[kind]}
    if kind=='assessments' and (row.docstatus!=1 or row.status!='Completed'):out['total_score']=None;out['submitted_at']=None
    if kind=='treatments':
        # Copying the patient's task must not reveal a reassigned parent order.
        if not _visible_link('Rehab Order',row.rehab_order,grant.granted_by):return None
        parent=frappe.db.get_value('Rehab Order',row.rehab_order,['patient','company','status','therapy_type','reviewed_at'],as_dict=True)
        if not parent or parent.patient!=grant.patient or parent.company!=grant.company or parent.therapy_type!=row.therapy_type or parent.status not in ('Awaiting Signature','Authorized','Cancelled') or not parent.reviewed_at:return None
        out['plan_status']=parent.status
        if row.status=='Completed':
            permitted=fields_allowed('Therapy Session',{'patient','company','docstatus','rehab_treatment_task'},grant.granted_by)
            if not permitted or (row.therapy_session and not _visible_link('Therapy Session',row.therapy_session,grant.granted_by)):
                out['actual_record_submitted']=None
            elif not row.therapy_session:out['actual_record_submitted']=False
            else:
                session=frappe.db.get_value('Therapy Session',row.therapy_session,['patient','company','docstatus','rehab_treatment_task'],as_dict=True)
                out['actual_record_submitted']=bool(session and session.patient==grant.patient and session.company==grant.company and session.docstatus==1 and session.rehab_treatment_task==row.name)
    return out

def projected_rows(grant,kind):
    source=SOURCES[kind]
    rows=frappe.get_list(source['dt'],filters=source_filters(grant,kind),fields=source['fields'],order_by=source['order'],limit_page_length=MAX_CANDIDATES+1)
    if len(rows)>MAX_CANDIDATES:frappe.throw('本人记录超过完整核验上限，请联系医院核对档案范围。')
    return [value for row in rows if (value:=project(grant,kind,row)) is not None]


def timeline(grant,kind,page_number):
    if kind not in SOURCES:frappe.throw('患者记录类型无效。')
    if not available(grant,kind):deny('医院来源资料的当前读取权限不足。')
    with as_user(grant.granted_by):
        values=projected_rows(grant,kind)
    offset=(page_number-1)*30
    return dict(kind=kind,rows=values[offset:offset+30],page=page_number,has_more=len(values)>offset+30,as_of=str(now_datetime()),scope='本人在本授权机构内的当前可见记录；非全院或HIS完整性证明')


def dashboard(grant,person):
    profile=None
    if fields_allowed('Patient',{'patient_name','mobile','phone'},grant.granted_by):profile=dict(patient_name=person.patient_name,mobile=person.mobile or '',phone=person.phone or '')
    result=dict(profile=profile,company=grant.company,timezone=get_system_timezone(),as_of=str(now_datetime()),sources={},today=[],progress=None,external_notifications_sent=False)
    day=getdate(today())
    with as_user(grant.granted_by):
        for kind in SOURCES:
            readable=available(grant,kind);result['sources'][kind]=dict(available=readable)
            if not readable:continue
            rows=projected_rows(grant,kind)
            result['sources'][kind]['count']=len(rows)
            if kind=='treatments':
                today_rows=[r for r in rows if r['status'] in ('Scheduled','Accepted') and r['plan_status']!='Cancelled' and r.get('starts_at') and get_datetime(r['starts_at']).date()==day]
                progress={}
                for row in rows:
                    state=('Completed' if row.get('actual_record_submitted') is True else 'CompletedUnverified') if row['status']=='Completed' else 'PlanCancelled' if row['plan_status']=='Cancelled' else row['status']
                    progress[state]=progress.get(state,0)+1
                result['progress']=progress
            elif kind=='assessments':today_rows=[r for r in rows if r['status'] in ('Assigned','In Progress') and r.get('due_date') and getdate(r['due_date'])==day]
            elif kind=='followups':today_rows=[r for r in rows if r['status']=='Pending' and r.get('due_on') and getdate(r['due_on'])==day]
            else:continue
            result['sources'][kind]['today_has_more']=len(today_rows)>100
            result['today'].extend(dict(kind=kind,record=row) for row in today_rows[:100])
    return result
