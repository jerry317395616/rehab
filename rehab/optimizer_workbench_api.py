"""Scoped workbench projections; original solver and atomic write APIs remain authoritative."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import nowdate,get_datetime,get_system_timezone
from rehab import optimization_api as O,schedule_workbench_api as W,scheduling_api as S
from rehab.optimization_permissions import RUN,reader
from rehab.optimization_input import risk_digest
from rehab.optimizer_view_rules import date_window,summary,timeline
from rehab.inpatient_context import readable_document

RUN_FIELDS={'company','operator','status','plan_kind','requests','starts_on','ends_on','created_at','modified','applied_by','applied_at','close_reason','policy_json','content_digest'}
INTERNAL_RUN_FIELDS={'input_snapshot','result_json','task_names'}


def access(planning=False):
    W.access()
    if not reader(frappe.session.user) or not W.allowed(RUN,RUN_FIELDS):S._deny('未获授权读取完整排程方案字段。')
    # Level1 intentionally seals the raw anonymous solver model. Only a scoped
    # projection is returned after checking every clinical source, as in the
    # original optimizer API; additional field restrictions still fail closed.
    meta=frappe.get_meta(RUN)
    if any(meta.get_field(f).permlevel!=1 and not W.allowed(RUN,{f}) for f in INTERNAL_RUN_FIELDS):S._deny('排程方案内部字段另有读取限制。')
    if planning and not S._planner():S._deny('仅排程人员可新建或调整方案。')


def order_source(name):
    order=W.read_order(name)
    if not order:S._deny('没有读取完整医嘱、患者或执行规则的权限。')
    return order


def read_run(name):
    access();doc=O.read_run(name)
    for row in doc.requests:order_source(row.rehab_order)
    return doc


def order_identity(order):
    person=readable_document('Patient',order.patient)
    return dict(patient=order.patient,patient_name=person.patient_name if person else '患者身份不可读取',
        inpatient_record=order.get('inpatient_record'),patient_encounter=order.get('patient_encounter'),care_setting=order.get('care_setting'))


@business_whitelist()
def get_options():
    access()
    return dict(today=nowdate(),timezone=get_system_timezone(),can_plan=S._planner(),max_orders=30,max_sessions=100,max_days=14)


@business_whitelist()
def get_orders(starts_on=None,ends_on=None,search='',company='',department='',patient='',page=1):
    access(True);left,right=S._rule(date_window,starts_on or nowdate(),ends_on or starts_on or nowdate(),nowdate())
    if not W.allowed('Rehab Order',W.ORDER_FIELDS):S._deny('不能读取候选医嘱字段。')
    page=S._rule(S.integer,page,'页码')
    if not 1<=page<=10000:frappe.throw('页码无效。')
    f=W.common(company,department,patient);f={('clinical_department' if k=='department' else k):v for k,v in f.items()}
    f.update(status=['in',['Pending Review','Awaiting Signature','Authorized']],start_date=['<=',right])
    values=W.search_query('Rehab Order',['name',*sorted(W.ORDER_FIELDS)],f,W.text(search,'检索词',100),order_by='start_date asc,name asc',limit_page_length=501)
    if len(values)>500:frappe.throw('候选医嘱超过500张，请限定机构、科室、患者或检索词。')
    rows=[]
    for value in values:
        if value.end_date and str(value.end_date)<left:continue
        value['capacity']=W.capacity(value)
        if value['capacity']['remaining']==0:continue
        order=W.read_order(value.name);value['execution']=W.execution(order);value['issue']=''
        if order:value.update(order_identity(order))
        else:value['issue']='医嘱内容读取范围不足，须由有权限人员核对。'
        value['selectable']=bool(order and value['capacity']['verified'])
        rows.append(value)
    return dict(orders=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=page*20<len(rows),starts_on=left,ends_on=right)


@business_whitelist()
def get_order_options(rehab_order):
    access(True);order=order_source(rehab_order);data=W.get_planning_options(rehab_order)
    data['identity']=order_identity(order);data['risk_digest']=risk_digest(order)
    if not W.allowed('Rehab Resource',{'resource_name','resource_type','company','department','enabled','area'}):data['resources']=[]
    if not W.allowed('Rehab Therapy Team',{'team_name'}):data['teams']=[]
    data['warnings']=[data['execution']['reason']] if not data['execution']['order_ready'] else []
    data['rule_note']='当前医嘱限制；运营设置不能放宽医嘱，保存时重新核验。'
    return data


def context(doc):
    value=O.public(doc);requests=[];changed=[];directories={}
    frozen=json.loads(doc.input_snapshot)['requests'];versions={r.rehab_order:r for r in doc.requests}
    for request in frozen:
        order=order_source(request['rehab_order']);identity=order_identity(order);version=versions[order.name]
        request=dict(request)
        if any(not O.visible_appointment(name) for name in request.get('native_appointments',[])):
            request.pop('native_appointments',None);request['native_appointments_redacted']=True
        current=risk_digest(order)==version.risk_digest and str(get_datetime(order.modified))==str(get_datetime(version.order_modified))
        if not current:changed.append(order.name)
        requests.append(dict(**request,**identity,therapy_type=order.therapy_type,clinical_department=order.clinical_department,company=order.company,execution=W.execution(order),source_current=current))
        if order.clinical_department not in directories:directories[order.clinical_department]=W.resource_directory({'company':order.company,'department':order.clinical_department})
    resources={k:v for directory in directories.values() for k,v in directory.items()}
    for row in value['assignments']:
        for key in ('room','equipment'):row[key+'_label']=resources[row[key]].resource_name if row.get(key) in resources else ('资源名称不可读取' if row.get(key) else None)
        if not W.allowed('Rehab Therapy Team',{'team_name'}):row['team_label']=None
    value.update(requests=requests,summary=summary(requests,value['assignments']),changed_orders=changed,can_apply=value['can_edit'] and not changed,manual_jobs=sorted({r['job'] for h in value['history'] for r in h['changes']}))
    return value


@business_whitelist()
def get_run(name):return context(read_run(name))


@business_whitelist()
def get_runs(page=1,status=''):
    access();value=O.get_runs(page,status or None)
    for row in value['runs']:row['operator_name']=frappe.db.get_value('User',row.operator,'full_name') or '未设置姓名'
    return value


@business_whitelist()
def get_timeline(name,date,group_by='assigned_to'):
    doc=read_run(name);day=W.day_value(date)
    if not str(doc.starts_on)<=day<=str(doc.ends_on):frappe.throw('请选择方案日期范围内的一天。')
    if group_by not in ('assigned_to','room','equipment','patient'):frappe.throw('方案资源视图无效。')
    value=context(doc);board=W.get_board(date=day,company=doc.company,group_by=group_by)
    return timeline(board,value['assignments'],value['manual_jobs'],value['tasks'],doc.status=='Applied')


@business_whitelist(methods=['POST'])
def preview(requests,policy,request_id):
    access(True);rows=O.rule(O.normalize_requests,requests)
    for row in rows:order_source(row['rehab_order'])
    # Preserve original idempotency even if reservations changed after a lost
    # preview response. The original API validates the fingerprint and owner.
    if isinstance(request_id,str) and O.re.fullmatch('[A-Za-z0-9_-]{8,128}',request_id):
        existing=frappe.db.get_value(RUN,{'request_key':O.digest({'actor':frappe.session.user,'request_id':request_id})},'name')
        if existing:
            result=O.preview(rows,policy,request_id);return get_run(result['run']['name'])
    for row in rows:
        order=order_source(row['rehab_order']);budget=W.capacity(order)
        if not budget['verified']:frappe.throw('医嘱剩余次数的来源范围不完整，须核验后再生成方案。')
        if row['count']>budget['remaining']:frappe.throw('申请次数超过去重后的医嘱剩余可排次数。')
    result=O.preview(rows,policy,request_id);return get_run(result['run']['name'])


@business_whitelist(methods=['POST'])
def adjust_run(name,expected_modified,changes,reason):
    access(True);read_run(name);O.adjust_run(name,expected_modified,changes,reason);return get_run(name)


@business_whitelist(methods=['POST'])
def apply_run(name,expected_modified,risk_acknowledged=0,accept_feasible=0):
    access(True);read_run(name);O.apply_run(name,expected_modified,risk_acknowledged,accept_feasible);return get_run(name)


@business_whitelist(methods=['POST'])
def cancel_run(name,expected_modified,reason):
    access(True);read_run(name);O.cancel_run(name,expected_modified,reason);return get_run(name)
