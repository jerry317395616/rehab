"""Read-only own work history, checked against each currently visible source."""
from rehab.function_access import business_whitelist
import frappe
from frappe.utils import now_datetime, get_system_timezone
from rehab.activity_metrics import MAX_SOURCE_ROWS, _visible_documents
from rehab.assessment_api import _visible_link
from rehab.permissions import has_app_permission
from rehab.personal_ledger_rules import PAGE_SIZE, request
from rehab.protocol_api import checked
from rehab.protocol_permissions import fields_allowed
from rehab.read_projection import read_view

SPECS={
 'assessments':dict(doctype='Rehab Assessment Task',actor='submitted_by',at='submitted_at',
                    filters={'docstatus':1,'status':'Completed'},fields={'patient','company','submitted_by','submitted_at','status','template_name_snapshot'},
                    title='评估归档',label='template_name_snapshot',route='assessment'),
 'treatments':dict(doctype='Rehab Treatment Task',actor='closed_by',at='closed_at',
                   filters={'docstatus':0,'status':'Completed'},fields={'patient','company','closed_by','closed_at','status','therapy_type'},
                   title='治疗任务标记完成',label='therapy_type',route='treatment'),
 'nursing':dict(doctype='Rehab Nursing Task',actor='completed_by',at='completed_at',
                filters={'docstatus':0,'status':'Completed','requires_execution':1},fields={'patient','company','completed_by','completed_at','status','requires_execution','therapy_type'},
                title='护理实际执行',label='therapy_type',route='nursing'),
 'followups':dict(doctype='Rehab Followup Record',actor='recorded_by',at='submitted_at',
                  filters={'status':'Submitted','outcome':'Completed'},fields={'patient','company','recorded_by','submitted_at','status','outcome','followup_plan','followup_task','record_json','task_snapshot','content_digest'},
                  title='随访完成并归档',label=None,route='followup'),
}


def unavailable(kind,period,reason):
    return dict(kind=kind,available=False,reason=reason,total=None,rows=[],page=period['page'],has_more=False)


def _sources_allowed(dt,fields):
    return (all(frappe.has_permission(d,'read') for d in (dt,'Patient','Company')) and
            fields_allowed(dt,set(fields)) and fields_allowed('Patient',{'patient_name'}))


def _followup_valid(doc):
    from rehab.followup_api import check_source
    from rehab.followup_permissions import PLAN,TASK,source_fields_allowed
    from rehab.followup_reminder import PLAN_FIELDS
    from rehab.followup_rules import record_digest
    if (not source_fields_allowed() or not all(frappe.has_permission(dt,'read') for dt in (PLAN,TASK)) or
        not fields_allowed(PLAN,PLAN_FIELDS) or not fields_allowed(TASK,{'patient','company','followup_plan','status','completed_record'}) or
        not doc.followup_plan or not doc.followup_task or not _visible_link(PLAN,doc.followup_plan) or not _visible_link(TASK,doc.followup_task)):
        return False
    plan=frappe.get_doc(PLAN,doc.followup_plan);task=frappe.get_doc(TASK,doc.followup_task)
    saved=list(getattr(frappe.local,'message_log',[]) or [])
    try:
        check_source(plan)
        return (doc.content_digest==record_digest(doc) and task.status=='Completed' and task.completed_record==doc.name and
                task.followup_plan==plan.name and task.patient==doc.patient==plan.patient and task.company==doc.company==plan.company)
    except (frappe.PermissionError,frappe.ValidationError,ValueError,TypeError,KeyError):
        return False
    finally:frappe.local.message_log=saved


def _reviews(period,actor):
    dt='Rehab Order Event';fields={'rehab_order','actor','action','from_status','to_status','event_time'}
    if (not _sources_allowed(dt,fields) or not frappe.has_permission('Rehab Order','read') or
        not fields_allowed('Rehab Order',{'patient','company'})):
        return None
    bounds=[period['start']+' 00:00:00',period['end']+' 23:59:59.999999']
    rows=frappe.get_list(dt,filters={'actor':actor,'action':['in',['Accepted','Rejected']],'event_time':['between',bounds]},
                         fields=['name'],order_by='event_time desc,name desc',limit_page_length=MAX_SOURCE_ROWS+1)
    if len(rows)>MAX_SOURCE_ROWS:return None
    result=[];parents={};links={}
    for row in rows:
        event=frappe.get_doc(dt,row.name)
        if not frappe.has_permission(dt,'read',doc=event):continue
        if event.from_status!='Pending Review' or (event.action,event.to_status) not in (('Accepted','Awaiting Signature'),('Rejected','Rejected')):continue
        if event.rehab_order not in parents:
            if not _visible_link('Rehab Order',event.rehab_order):parents[event.rehab_order]=None
            else:parents[event.rehab_order]=frappe.get_doc('Rehab Order',event.rehab_order)
        parent=parents[event.rehab_order]
        if not parent:continue
        for doctype,name in (('Patient',parent.patient),('Company',parent.company)):
            if (doctype,name) not in links:links[doctype,name]=_visible_link(doctype,name)
        if not all(links[x] for x in (('Patient',parent.patient),('Company',parent.company))):continue
        result.append(dict(name=event.rehab_order,when=str(event.event_time),title='临床确认' if event.action=='Accepted' else '临床退回',
                           description='医嘱 '+event.rehab_order,patient=None,patient_name=None,route='review'))
    return result


@business_whitelist(methods=['POST'])
def get_options():
    if not has_app_permission():frappe.throw('当前账号没有康复工作台访问权限。',frappe.PermissionError)
    now=now_datetime()
    return dict(today=str(now.date()),timezone=get_system_timezone())


@business_whitelist(methods=['POST'])
@read_view
def get_my_ledger(kind,start,end,page=1):
    if not has_app_permission():frappe.throw('当前账号没有康复工作台访问权限。',frappe.PermissionError)
    now=now_datetime();period=checked(request,kind,start,end,page,now.date());actor=frappe.session.user
    reason='当前账号不能完整读取记录及其患者、机构或原始来源。'
    try:
        if kind=='reviews':
            values=_reviews(period,actor)
        else:
            spec=SPECS[kind];dt=spec['doctype']
            if not _sources_allowed(dt,spec['fields']):return unavailable(kind,period,reason)
            bounds=[period['start']+' 00:00:00',period['end']+' 23:59:59.999999']
            filters={**spec['filters'],spec['actor']:actor,spec['at']:['between',bounds]}
            docs=_visible_documents(dt,filters,{},order_by=spec['at']+' desc,name desc')
            if docs is None:return unavailable(kind,period,'记录超过完整核验上限，请缩小日期范围。')
            values=[];patients={}
            for doc in docs:
                if kind=='followups' and not _followup_valid(doc):return unavailable(kind,period,'随访原始就诊或归档来源不可核对，请联系医院核验。')
                if doc.patient not in patients:patients[doc.patient]=frappe.get_doc('Patient',doc.patient).get('patient_name')
                values.append(dict(name=doc.followup_task if kind=='followups' else doc.name,when=str(doc.get(spec['at'])),
                    title=spec['title'],description=doc.get(spec['label']) if spec['label'] else '随访节点',
                    patient=doc.patient,patient_name=patients[doc.patient],route=spec['route']))
        if values is None:return unavailable(kind,period,reason)
        start_index=(period['page']-1)*PAGE_SIZE
        return dict(kind=kind,available=True,reason='',total=len(values),rows=values[start_index:start_index+PAGE_SIZE],
                    start=period['start'],end=period['end'],page=period['page'],has_more=start_index+PAGE_SIZE<len(values),as_of=str(now),timezone=get_system_timezone())
    except (frappe.PermissionError,frappe.DoesNotExistError):
        return unavailable(kind,period,reason)
