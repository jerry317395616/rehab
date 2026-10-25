"""Small own-patient views through the hospital issuer's current native scopes."""
from datetime import timedelta
import frappe
from frappe.utils import today,getdate,get_datetime,now_datetime,get_system_timezone
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_api import as_user,deny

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
    if kind=='treatments' and not fields_allowed('Rehab Order',{'patient','company','status','therapy_type'},grant.granted_by):return False
    if kind=='assessments':
        from rehab.quality_case_sources import assessment_allowed
        if not assessment_allowed(grant.granted_by):return False
    return True

def source_filters(grant,kind):
    filters=dict(SOURCES[kind]['filters'],patient=grant.patient,company=grant.company)
    if kind=='treatments':
        parents=frappe.get_list('Rehab Order',filters={'patient':grant.patient,'company':grant.company},pluck='name',limit_page_length=50001)
        if len(parents)>50000:frappe.throw('患者来源计划过多，请医院核对档案范围。')
        filters['rehab_order']=['in',parents or ['__no_current_parent__']]
    return filters

def project(grant,kind,row):
    out={key:row.get(key) for key in OUTPUT[kind]}
    if kind=='assessments' and (row.docstatus!=1 or row.status!='Completed'):out['total_score']=None;out['submitted_at']=None
    if kind=='treatments':
        # Copying the patient's task must not reveal a reassigned parent order.
        if not _visible_link('Rehab Order',row.rehab_order,grant.granted_by):return None
        parent=frappe.db.get_value('Rehab Order',row.rehab_order,['patient','company','status','therapy_type'],as_dict=True)
        if not parent or parent.patient!=grant.patient or parent.company!=grant.company or parent.therapy_type!=row.therapy_type:return None
        out['plan_status']=parent.status
        if row.status=='Completed':
            permitted=fields_allowed('Therapy Session',{'patient','company','docstatus','rehab_treatment_task'},grant.granted_by)
            session=frappe.db.get_value('Therapy Session',row.therapy_session,['patient','company','docstatus','rehab_treatment_task'],as_dict=True) if row.therapy_session and permitted and _visible_link('Therapy Session',row.therapy_session,grant.granted_by) else None
            out['actual_record_submitted']=bool(session and session.patient==grant.patient and session.company==grant.company and session.docstatus==1 and session.rehab_treatment_task==row.name) if permitted else None
    return out

def timeline(grant,kind,page_number):
    if kind not in SOURCES:frappe.throw('患者记录类型无效。')
    if not available(grant,kind):deny('医院来源资料的当前读取权限不足。')
    source=SOURCES[kind]
    with as_user(grant.granted_by):
        rows=frappe.get_list(source['dt'],filters=source_filters(grant,kind),fields=source['fields'],order_by=source['order'],limit_start=(page_number-1)*30,limit_page_length=31)
        values=[value for row in rows[:30] if (value:=project(grant,kind,row)) is not None]
    return dict(kind=kind,rows=values,page=page_number,has_more=len(rows)>30,as_of=str(now_datetime()),scope='本人在本授权机构内的当前可见记录；非全院或HIS完整性证明')

def dashboard(grant,person):
    profile=None
    if fields_allowed('Patient',{'patient_name','mobile','phone'},grant.granted_by):profile=dict(patient_name=person.patient_name,mobile=person.mobile or '',phone=person.phone or '')
    result=dict(profile=profile,company=grant.company,timezone=get_system_timezone(),as_of=str(now_datetime()),sources={},today=[],progress=None,external_notifications_sent=False)
    date=getdate(today());tomorrow=date+timedelta(days=1)
    with as_user(grant.granted_by):
        for kind,source in SOURCES.items():
            readable=available(grant,kind);result['sources'][kind]=dict(available=readable)
            if not readable:continue
            filters=source_filters(grant,kind)
            # Native get_count builds the issuer's permission query; no hidden counts.
            result['sources'][kind]['count']=frappe.get_list(source['dt'],filters=filters,fields=[{'COUNT':'name','as':'total'}])[0].total
            if kind=='treatments':filters.update(status=['in',['Scheduled','Accepted']],starts_at=['between',[str(date)+' 00:00:00',str(date)+' 23:59:59.999999']])
            elif kind=='assessments':filters.update(status=['in',['Assigned','In Progress']],due_date=str(date))
            elif kind=='followups':filters.update(status='Pending',due_on=str(date))
            else:continue
            rows=frappe.get_list(source['dt'],filters=filters,fields=source['fields'],order_by=source['order'],limit_page_length=101)
            result['sources'][kind]['today_has_more']=len(rows)>100
            for row in rows[:100]:
                value=project(grant,kind,row)
                if value:result['today'].append(dict(kind=kind,record=value))
        # Planned task statuses are operational progress, not a claim of treatment efficacy.
        if available(grant,'treatments'):
            grouped=frappe.get_list('Rehab Treatment Task',filters=source_filters(grant,'treatments'),fields=['status',{'COUNT':'name','as':'total'}],group_by='status',limit_page_length=20)
            result['progress']={row.status:int(row.total) for row in grouped}
    return result
