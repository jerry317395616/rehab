"""Native ProComponents nursing entry over existing clinical commands and receipts."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime,nowdate,getdate,get_system_timezone
from rehab import treatment_v9_api as V,treatment_v9_nursing as N,treatment_v9_store as S,nursing_api as A,nursing_workbench_api as W
from rehab import workbench_v15_store as B
from rehab.screening_api import atomic
from rehab.assessment_rules import integer

READ={'Rehab Manager','Rehab Physician','Rehab Nurse','Rehab Therapist','Rehab Clinical Reviewer','Rehab Auditor'}
NURSE={'nursing_check','nursing_observation_save','nursing_observation_submit','nursing_observation_delete','nursing_handover',
       'nursing_record_create','nursing_record_save','nursing_record_submit','nursing_handover_recheck'}
VIEWS={'all','verify','mismatch','execution','draft','completed','checked','closed','observations','handovers','workload','treatments'}


def access():
    S.access()
    if not B.roles()&READ:S.deny('当前岗位没有护理工作站权限。')


def action_access(action):
    access();roles=B.roles()
    if action not in N.ACTIONS:S.deny('护理操作无效。')
    if action in NURSE and 'Rehab Nurse' not in roles:S.deny('当前护士岗位已撤回或未授权。')
    if action in ('nursing_assign','nursing_replace') and not roles&{'Rehab Manager','Rehab Physician'}:S.deny('当前岗位不能维护护理派工。')
    if action=='nursing_close' and not roles&{'Rehab Nurse','Rehab Manager','Rehab Physician'}:S.deny()
    if action=='nursing_record_cancel' and not roles&{'Rehab Nurse','Rehab Manager'}:S.deny()
    if action=='nursing_handover_review' and not roles&{'Rehab Physician','Rehab Clinical Reviewer'}:S.deny()
    if action=='nursing_print' and not S.can_write():S.deny()


@business_whitelist(methods=['GET'])
def options():
    access();return dict(companies=B.choices('Company'),departments=B.choices('Medical Department'),now=str(now_datetime()),timezone=get_system_timezone(),
        default_scope='visible' if S.manager() or 'Rehab Auditor' in B.roles() else 'mine',can_assign=bool(B.roles()&{'Rehab Manager','Rehab Physician'}),can_cancel_record=S.manager(),can_view_treatments=bool(B.roles()&{'Rehab Manager','Rehab Nurse','Rehab Auditor'}))


def filters(value):
    data=frappe.parse_json(value) or {}
    if not isinstance(data,dict):frappe.throw('护理查询格式无效。')
    allowed={'company','department','starts_on','ends_on','scope','view','search','status','patient','encounter','patient_episode','assigned_to','therapy_type','care_setting','treatment_status'}
    if set(data)-allowed:frappe.throw('护理查询字段无效。')
    if data.get('view','all') not in VIEWS or data.get('scope','mine') not in ('mine','visible'):frappe.throw('护理视图或责任范围无效。')
    start=str(getdate(data.get('starts_on') or nowdate()));end=str(getdate(data.get('ends_on') or start))
    if start>end or (getdate(end)-getdate(start)).days>30:frappe.throw('请选择不超过31天的有效护理日期范围。')
    data.update(starts_on=start,ends_on=end)
    for key in ('company','department','search','status','patient','encounter','patient_episode','assigned_to','therapy_type','care_setting'):
        if data.get(key):data[key]=B.text(data[key],key,100 if key=='search' else 140)
    if data.get('company') and not B.in_scope(frappe.session.user,'Company',data['company']):S.deny()
    if data.get('department') and not B.in_scope(frappe.session.user,'Medical Department',data['department']):S.deny()
    return data


@business_whitelist(methods=['GET'])
def queue(values=None,page=1):
    access();roles=B.roles();args=filters(values);index=S.rule(integer,page,'页码')
    if not 1<=index<=10000:frappe.throw('页码无效。')
    if args.get('view')=='treatments':
        from rehab.ward_nursing_api import queue as ward_queue
        value=ward_queue(args,index)
    else:value=V.queue('05',args,index)
    access()
    if B.roles()!=roles:S.deny('护理岗位授权已变化，请重新查询。')
    return value


@business_whitelist(methods=['GET'])
def detail(name):
    access();value=V.detail('05',name);doc=A.read_task(name) if value.get('capabilities',{}).get('can_verify') or value.get('can_observe') or S.manager() else None
    if doc:
        from rehab.workbench_v15_tasks import episode
        value['episode']=B.checked(episode,doc,value['encounter_key']) or ''
    value.update(now=str(now_datetime()),timezone=get_system_timezone(),can_assign=bool(B.roles()&{'Rehab Manager','Rehab Physician'}))
    return value


@business_whitelist(methods=['GET'])
def record(task,name=None):
    access();return W.get_record_workspace(task,name)


@business_whitelist(methods=['GET'])
def clock():
    access();return dict(now=str(now_datetime()),timezone=get_system_timezone())


@business_whitelist(methods=['GET'])
def therapy(name):
    access()
    from rehab.ward_nursing_api import detail as ward_detail
    return ward_detail(name)


@business_whitelist(methods=['POST'])
def sheet_preview(data):
    action_access('nursing_sheet_print')
    from rehab.nursing_sheet import preview
    return preview(frappe.parse_json(data))


@business_whitelist(methods=['GET'])
def directory(task,kind='recipient'):
    access();doc,parent,order,encounter=N._scope(task)
    if kind=='nurse':
        if not B.roles()&{'Rehab Manager','Rehab Physician'}:S.deny()
        roles=['Rehab Nurse']
    elif kind=='recipient':N._own(doc);roles=['Rehab Physician','Rehab Clinical Reviewer']
    else:frappe.throw('人员类别无效。')
    members=frappe.get_all('Has Role',filters={'parenttype':'User','role':['in',roles]},pluck='parent',limit_page_length=5001)
    delegated=frappe.get_all('Rehab Individual Authorization',filters={'function_key':['in',roles],'enabled':1},or_filters=[['valid_until','is','not set'],['valid_until','>=',frappe.utils.today()]],pluck='account',limit_page_length=5001)
    members=set(members).union(delegated)
    if len(members)>5000:frappe.throw('候选人员过多，请限定机构权限。')
    people=frappe.get_all('User',filters={'name':['in',members or ['__none__']],'enabled':1,'user_type':'System User'},fields=['name','full_name'],order_by='full_name,name',limit_page_length=1001)
    if len(people)>1000:frappe.throw('候选人员过多，请限定机构权限。')
    result=[]
    for person in people:
        if not B.roles(person.name)&set(roles):continue
        if B.checked(S.staff,person.name,doc.patient,encounter,doc.company,professional=kind=='recipient'):
            result.append(dict(value=person.name,label=person.full_name or '姓名未登记'))
    return dict(people=result)


@business_whitelist(methods=['GET'])
def appointments(company,department,search=''):
    access()
    if not B.roles()&{'Rehab Manager','Rehab Physician'}:S.deny()
    if not B.scope(company,department):S.deny()
    from rehab import scheduling_api as T
    from rehab.workbench_v15_tasks import TF
    from rehab.protocol_permissions import fields_allowed
    if not fields_allowed(T.TASK,set(TF)):S.deny()
    rows=frappe.get_list(T.TASK,filters={'company':company,'department':department,'status':['in',['Scheduled','Accepted']]},fields=['name',*TF],order_by='starts_at,name',limit_page_length=2001)
    if len(rows)>2000:frappe.throw('可派工预约超过在线范围，请按科室限定权限。')
    term=B.text(search or '','预约检索词',100,False).casefold();result=[];orders={}
    active=set(frappe.get_all(A.TASK,filters={'treatment_task':['in',[r.name for r in rows] or ['__none__']],'status':['in',['Assigned','Verified','Mismatch','Completed']]},pluck='treatment_task',limit_page_length=2001))
    for row in rows:
        if row.name in active or term and term not in (row.name+' '+row.patient+' '+(row.patient_name or '')+' '+row.therapy_type).casefold():continue
        if row.rehab_order not in orders:orders[row.rehab_order]=B.checked(T._order,row.rehab_order,planning=True)
        if orders[row.rehab_order]:result.append(dict(value=row.name,label=f'{row.patient_name} · {row.therapy_type} · {row.starts_at} · {row.name}'))
    return dict(people=result[:100],total=len(result),has_more=len(result)>100)


@business_whitelist(methods=['GET'])
def appointment(name):
    access()
    if not B.roles()&{'Rehab Manager','Rehab Physician'}:S.deny()
    from rehab import scheduling_api as T
    parent=T._read(name);order=T._order(parent.rehab_order,planning=True);value=W.resolve(treatment_task=name)
    value.update(parent={k:parent.get(k) for k in ('name','modified','patient','patient_name','company','department','therapy_type','starts_at','ends_at','status')},nurses=A.get_options(name)['nurses'])
    return value


@business_whitelist(methods=['GET'])
def resolve(code):
    access();code=B.text(code,'护理任务或条码',4096)
    if code.startswith('RHB-SHEET:'):
        from rehab.nursing_sheet import resolve as resolve_sheet
        from rehab.ward_nursing_api import detail as ward_detail
        value=resolve_sheet(code);return dict(value,source_kind='treatment',detail=ward_detail(value['treatment_task']))
    if code.startswith('RHB-NURSE:'):value=N.resolve_print(code)
    else:value=dict(nursing_task=code,current=True,message='已读取当前护理任务，办理时重新核验版本。')
    context=detail(value['nursing_task'])
    return dict(value,detail=context)


def current(action,value):
    action_access(action)
    result=dict(value)
    # Recover the original request without converting a historical receipt to
    # a new action. Every underlying native reference is rechecked by V.receipt.
    return result


@business_whitelist(methods=['POST'])
@atomic
def command(action,request_id,data):
    action_access(action);data=frappe.parse_json(data)
    if action in ('nursing_assign','nursing_replace'):
        if not isinstance(data,dict) or 'Rehab Nurse' not in B.roles(data.get('assigned_to')):frappe.throw('所选护理人员的当前护士岗位未授权或已撤回。')
    value=V.command(action,request_id,data)
    return dict(accepted=True,request_id=request_id,result=current(action,value))


@business_whitelist(methods=['POST'])
def receipt(action,request_id):
    action_access(action);value=V.receipt(request_id)
    if value.get('found'):
        op=frappe.get_doc(S.OP,value['operation'])
        if op.action!=action:S.deny('原请求不属于所选护理操作。')
    return dict(found=bool(value.get('found')),accepted=bool(value.get('found')),request_id=request_id,result=current(action,value) if value.get('found') else None)
