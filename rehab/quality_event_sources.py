"""Visible, explicitly admission-linked clinical occurrences for human review."""
import frappe
from frappe.utils import get_datetime,now_datetime
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.quality_case_sources import episode
from rehab.quality_event_rules import session_time,assessment_time,classify,order_matches,assessment_matches,treatment_snapshot,assessment_snapshot

MAX_ROWS=500
MAX_ORDERS=5000
SESSION_FIELDS={'patient','company','therapy_type','rehab_order','start_date','start_time'}
ORDER_FIELDS={'patient','company','therapy_type','inpatient_record','care_setting','clinical_department','status'}
ASSESSMENT_FIELDS={'patient','company','department','inpatient_record','patient_encounter','care_setting','status','assessed_at','submitted_at','template_name_snapshot','assessment_template'}


def permitted(dt,fields,user=None):
    return bool(frappe.has_permission(dt,'read',user=user) and fields_allowed(dt,fields,user))


def bound_treatment(admission,name,expected_at,lock=False):
    if not permitted('Therapy Session',SESSION_FIELDS) or not permitted('Rehab Order',ORDER_FIELDS):
        frappe.throw('缺少治疗来源或医嘱字段的当前读取权限。',frappe.PermissionError)
    if not _visible_link('Therapy Session',name):frappe.throw('无权读取该治疗来源。',frappe.PermissionError)
    if lock:frappe.db.sql('select name from `tabTherapy Session` where name=%s for update nowait',(name,))
    session=frappe.get_doc('Therapy Session',name,for_update=lock);session.check_permission('read')
    if not session.rehab_order or not _visible_link('Rehab Order',session.rehab_order):frappe.throw('无权读取该治疗医嘱。',frappe.PermissionError)
    if lock:frappe.db.sql('select name from `tabRehab Order` where name=%s for update nowait',(session.rehab_order,))
    order=frappe.get_doc('Rehab Order',session.rehab_order,for_update=lock);order.check_permission('read')
    if order.clinical_department and not _visible_link('Medical Department',order.clinical_department):frappe.throw('无权读取治疗来源科室。',frappe.PermissionError)
    if session.docstatus!=1 or not order_matches(order,admission,session):frappe.throw('所选治疗记录须已提交且明确关联同患者、机构、项目及本次住院。')
    try:snapshot=treatment_snapshot(session,order);at=get_datetime(snapshot['session']['occurred_at'])
    except (ValueError,TypeError,OverflowError):frappe.throw('治疗来源缺少有效的实际发生时间。')
    now=now_datetime();start=get_datetime(admission['admitted_at']);end=get_datetime(admission['discharged_at']) if admission['discharged_at'] else now
    if classify(at,start,end)!='Within' or at!=get_datetime(expected_at):frappe.throw('病例发生时间须与本次住院区间内的治疗来源一致。')
    return snapshot


def bound_assessment(admission,name,expected_at,lock=False):
    from rehab.quality_case_sources import assessment_allowed
    if not permitted('Rehab Assessment Task',ASSESSMENT_FIELDS) or not assessment_allowed():
        frappe.throw('缺少归档评估或评分字段的当前读取权限。',frappe.PermissionError)
    if not _visible_link('Rehab Assessment Task',name):frappe.throw('无权读取该评估来源。',frappe.PermissionError)
    if lock:
        frappe.db.sql('select name from `tabRehab Assessment Task` where name=%s for update nowait',(name,))
        frappe.db.sql("select name from `tabRehab Assessment Score` where parent=%s and parenttype='Rehab Assessment Task' and parentfield='responses' for update nowait",(name,))
    doc=frappe.get_doc('Rehab Assessment Task',name,for_update=lock);doc.check_permission('read')
    if not assessment_matches(doc,admission):frappe.throw('所选评估须已归档并明确关联同患者、机构及本次住院。')
    if doc.department and not _visible_link('Medical Department',doc.department):frappe.throw('无权读取评估来源科室。',frappe.PermissionError)
    try:value=assessment_snapshot(doc);at=get_datetime(value['assessed_at']);submitted=get_datetime(value['submitted_at'])
    except (ValueError,TypeError,KeyError,OverflowError):frappe.throw('归档评估的时间、量表版本或评分不一致。')
    now=now_datetime();start=get_datetime(admission['admitted_at']);end=get_datetime(admission['discharged_at']) if admission['discharged_at'] else now
    if submitted>now or classify(at,start,end)!='Within' or at!=get_datetime(expected_at):frappe.throw('病例发生时间须与本次住院区间内的归档评估一致。')
    return value


def candidates(inpatient_record):
    admission=episode(inpatient_record)
    from rehab.quality_permissions import scope
    if not scope(admission['company'],admission['department']):
        frappe.throw('无权读取此住院机构及科室的质控来源。',frappe.PermissionError)
    now=now_datetime();start=get_datetime(admission['admitted_at']);end=get_datetime(admission['discharged_at']) if admission['discharged_at'] else now
    if start>now or end<start or end>now:frappe.throw('实际入出院时间无效，请先核对住院资料。')
    output=[];sources={}
    session_ok=permitted('Therapy Session',SESSION_FIELDS) and permitted('Rehab Order',ORDER_FIELDS)
    sources['treatment']=dict(available=session_ok)
    if session_ok:
        # Admission identity comes from the explicit order, not a time range:
        # date-filtering first silently hid linked sessions with missing or
        # contradictory dates, precisely the records needing review.
        orders=frappe.get_list('Rehab Order',filters={'patient':admission['patient'],'company':admission['company'],
            'inpatient_record':inpatient_record,'care_setting':['in',['Inpatient','Bedside']]},fields=['name'],
            order_by='name asc',limit_page_length=MAX_ORDERS+1)
        if len(orders)>MAX_ORDERS:frappe.throw('本次住院的关联医嘱超过完整核对上限，请联系医院核对。')
        rows=frappe.get_list('Therapy Session',filters={'patient':admission['patient'],'company':admission['company'],'docstatus':1,
            'rehab_order':['in',[o.name for o in orders]]},fields=['name',*sorted(SESSION_FIELDS)],
            order_by='start_date asc,start_time asc,name asc',limit_page_length=MAX_ROWS+1) if orders else []
        if len(rows)>MAX_ROWS:frappe.throw('本次住院关联的治疗来源超过完整核对上限，请联系医院核对。')
        for row in rows:
            if not row.rehab_order or not _visible_link('Therapy Session',row.name) or not _visible_link('Rehab Order',row.rehab_order):continue
            order=frappe.get_doc('Rehab Order',row.rehab_order)
            if not order_matches(order,admission,row):continue
            if order.clinical_department and not _visible_link('Medical Department',order.clinical_department):continue
            try:at=session_time(row.start_date,row.start_time);state=classify(at,start,end)
            except (ValueError,TypeError,OverflowError):at=None;state='Invalid'
            output.append(dict(kind='Treatment',name=row.name,title=row.therapy_type or '',occurred_at=str(at) if at else '',time_status=state))
    assessment_ok=permitted('Rehab Assessment Task',ASSESSMENT_FIELDS)
    from rehab.quality_case_sources import assessment_allowed
    sources['assessment']=dict(available=assessment_ok,can_bind=bool(assessment_ok and assessment_allowed()))
    if assessment_ok:
        rows=frappe.get_list('Rehab Assessment Task',filters={'patient':admission['patient'],'company':admission['company'],
            'inpatient_record':inpatient_record,'status':'Completed','docstatus':1},fields=['name','docstatus',*sorted(ASSESSMENT_FIELDS)],
            order_by='assessed_at asc,name asc',limit_page_length=MAX_ROWS+1)
        if len(rows)>MAX_ROWS:frappe.throw('本次住院的归档评估来源超过完整核对上限，请联系医院核对。')
        for row in rows:
            if not assessment_matches(row,admission) or not _visible_link('Rehab Assessment Task',row.name):continue
            if row.department and not _visible_link('Medical Department',row.department):continue
            try:
                at=assessment_time(row.assessed_at);archived=assessment_time(row.submitted_at);state=classify(at,start,end)
                if not archived or archived>now or (at and at>archived):state='Invalid'
            except (ValueError,TypeError,OverflowError):at=None;state='Invalid'
            output.append(dict(kind='Assessment',name=row.name,title=row.template_name_snapshot or row.assessment_template or '',occurred_at=str(at) if at else '',time_status=state))
    output.sort(key=lambda r:(r['time_status']!='Within',r['occurred_at'] or '',r['kind'],r['name']))
    return dict(rows=output,sources=sources,as_of=str(now),note='仅列当前权限下与该次住院明确关联的已提交治疗及归档评估；时间缺失或不在住院区间的记录仅供核对，不能选择。未关联住院、其他医院系统或权限不可见的来源可能遗漏；不自动认定首次诊疗或全院覆盖。')
