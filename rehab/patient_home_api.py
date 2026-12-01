"""Home training plans and staff-attributed patient/family feedback."""
from rehab.function_access import business_whitelist, business_functions
import json
import frappe
from frappe.utils import getdate,get_datetime,now_datetime,nowdate
from rehab import patient_center_api as pc
from rehab.permissions import is_manager
from rehab.protocol_api import checked,request_key
from rehab.patient_portal_rules import text,canonical,digest
from rehab.screening_api import atomic
from rehab.patient_home_models import operation,plan_digest

PLAN='Rehab Home Training Plan';RECORD='Rehab Home Training Record';EVENT='Rehab Home Training Event';MAX=1000
FIELDS=('name','patient','company','encounter_key','title','instructions','frequency','precautions','starts_on','ends_on','assigned_to','status','created_by','created_at','activated_by','activated_at','closed_by','closed_at','close_reason','content_digest','modified')
RECORD_FIELDS=('name','plan','patient','company','encounter_key','reported_at','performed_on','reporter','report','adverse_event','adverse_notes','recorded_by','recorded_at','correction_of','correction_reason')


def clinician():return bool(is_manager() or {'Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse'}.intersection(business_functions()))
def reviewer():return bool(is_manager() or {'Rehab Physician','Rehab Clinical Reviewer'}.intersection(business_functions()))
def require_clinician():
    pc.access()
    if not clinician():frappe.throw('当前岗位不能维护家庭训练。',frappe.PermissionError)

def context(patient,encounter):
    person=pc.patient_doc(checked(text,patient,'患者'))
    _,selected=pc.encounter_context(person,checked(text,encounter,'就诊',160))
    if not selected or not selected.get('source_access',True):frappe.throw('家庭训练须关联有权读取的具体门诊或住院记录。',frappe.PermissionError)
    return person,selected

def save(doc,action):
    with operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc

def public(doc,fields=FIELDS):return {k:doc.get(k) for k in fields}

def log(doc,action,reason=''):
    snap={k:str(doc.get(k) or '') for k in FIELDS if k!='modified'}
    save(frappe.get_doc(dict(doctype=EVENT,plan=doc.name,actor=frappe.session.user,event_time=now_datetime(),action=action,
        reason=reason,snapshot_json=canonical(snap),snapshot_digest=digest(snap))),'event')

def read(name,lock=False):
    pc.access();name=checked(text,name,'训练计划')
    doc=frappe.get_doc(PLAN,name,for_update=lock);person,selected=context(doc.patient,doc.encounter_key)
    if selected['company']!=doc.company:frappe.throw('训练计划的患者、机构或就诊来源不一致。',frappe.PermissionError)
    if doc.content_digest!=plan_digest(doc):frappe.throw('训练计划来源摘要不一致，请联系管理员核对。')
    return doc

def values(title,instructions,frequency,precautions,starts_on,ends_on):
    if not starts_on:frappe.throw('请填写训练开始日期。')
    result=dict(title=checked(text,title,'计划名称',140),instructions=checked(text,instructions,'训练内容',8000),
        frequency=checked(text,frequency,'训练频次',500),precautions=checked(text,precautions,'注意事项',4000),
        starts_on=getdate(starts_on),ends_on=getdate(ends_on) if ends_on else None)
    if result['ends_on'] and result['ends_on']<result['starts_on']:frappe.throw('结束日期不能早于开始日期。')
    return result

def editable(doc):return bool(clinician() and (is_manager() or doc.created_by==frappe.session.user))

@business_whitelist(methods=['GET'])
def queue(company='',search='',status='',page=1):
    """Staff directory; every result retains the original patient/visit checks."""
    pc.access();page=pc._page(page)
    from rehab.assessment_api import _visible_link, _query_for
    company=checked(text,company,'机构',140,True)
    search=checked(text,search,'检索词',100,True)
    if company and not _visible_link('Company',company):
        frappe.throw('您没有此机构的访问权限。',frappe.PermissionError)
    if status not in ('','Draft','Active','Closed'):frappe.throw('训练计划状态无效。')
    # Generic access to these retained documents is deliberately disabled. Limit
    # candidates to native patient/company scopes, then apply the full source API.
    # _query_for compiles the framework's native row permissions; values never
    # enter SQL. Keep the complete bound before pagination, not a partial total.
    conditions=[f"patient in ({_query_for('Patient',frappe.session.user)})",f"company in ({_query_for('Company',frappe.session.user)})"]
    params=[]
    for field,value in (('company',company),('status',status)):
        if value:conditions.append(f'{field}=%s');params.append(value)
    if search:conditions.append('title like %s');params.append(pc.literal(search))
    names=frappe.db.sql(f"select name from `tab{PLAN}` where {' and '.join(conditions)} order by modified desc,name desc limit 2001",params,pluck=True)
    if len(names)>2000:frappe.throw('训练计划超过完整核验范围，请选择机构或缩小检索条件。')
    rows=[]
    for name in names:
        messages=list(getattr(frappe.local,'message_log',None) or [])
        try:
            doc=read(name)
        except frappe.PermissionError:
            frappe.local.message_log=messages
            continue
        person=pc.patient_doc(doc.patient)
        rows.append(dict(**public(doc),patient_name=person.patient_name,can_edit=doc.status=='Draft' and editable(doc)))
    start=(page-1)*20
    return dict(rows=rows[start:start+20],total=len(rows),page=page,has_more=len(rows)>start+20,can_create=clinician())

@business_whitelist(methods=['POST'])
def list_plans(patient,encounter='current',page=1):
    pc.access();page=pc._page(page);person,selected=context(patient,encounter)
    names=frappe.get_all(PLAN,filters={'patient':person.name,'company':selected['company'],'encounter_key':selected['key']},
        pluck='name',order_by='modified desc,name desc',limit_page_length=MAX+1)
    if len(names)>MAX:frappe.throw('本次就诊的训练计划过多，请联系管理员核对。')
    rows=[public(read(name)) for name in names[(page-1)*20:page*20]]
    return dict(rows=rows,page=page,has_more=len(names)>page*20,can_create=clinician(),
        notice='计划和反馈为工作人员登记；不会自动发送给患者，系统记录不等于患者实际完成或 CA 签章。')

@business_whitelist(methods=['POST'])
def get_plan(name):
    doc=read(name)
    rows=frappe.get_all(RECORD,filters={'plan':doc.name,'patient':doc.patient,'company':doc.company,'encounter_key':doc.encounter_key},
        fields=list(RECORD_FIELDS),order_by='reported_at desc,name desc',limit_page_length=MAX+1)
    if len(rows)>MAX:frappe.throw('训练反馈过多，请联系管理员核对。')
    events=frappe.get_all(EVENT,filters={'plan':doc.name},fields=['name','actor','event_time','action','reason','snapshot_json','snapshot_digest'],order_by='event_time desc,name desc',limit_page_length=MAX+1)
    if len(events)>MAX:frappe.throw('计划历史过多，请联系管理员核对。')
    history=[]
    for row in events:
        try:snapshot=json.loads(row.snapshot_json)
        except (ValueError,TypeError):frappe.throw('训练计划历史内容异常，请联系管理员。')
        if digest(snapshot)!=row.snapshot_digest:frappe.throw('训练计划历史摘要异常，请联系管理员。')
        history.append(dict(actor=row.actor,event_time=str(row.event_time),action=row.action,reason=row.reason,snapshot=snapshot))
    return dict(plan=public(doc),records=rows,history=history,can_edit=doc.status=='Draft' and editable(doc),
        can_activate=doc.status=='Draft' and reviewer(),can_record=doc.status=='Active' and clinician(),can_close=doc.status=='Active' and reviewer())

@business_whitelist(methods=['POST'])
@atomic
def create_plan(patient,encounter,title,instructions,frequency,precautions,starts_on,ends_on='',request_id=None):
    require_clinician();person,selected=context(patient,encounter);v=values(title,instructions,frequency,precautions,starts_on,ends_on)
    key=request_key('home-training-plan',request_id);signature=digest([person.name,selected['key'],{k:str(x or '') for k,x in v.items()}])
    found=frappe.db.get_value(PLAN,{'request_key':key},['name','request_digest'],as_dict=True)
    if found:
        if found.request_digest!=signature:frappe.throw('同一请求编号不能用于不同的训练计划。')
        return get_plan(found.name)
    doc=frappe.get_doc(dict(doctype=PLAN,patient=person.name,company=selected['company'],encounter_key=selected['key'],**v,
        assigned_to=frappe.session.user,status='Draft',created_by=frappe.session.user,created_at=now_datetime(),request_key=key,request_digest=signature))
    doc.content_digest=plan_digest(doc);save(doc,'create');log(doc,'Created');return get_plan(doc.name)

def check_version(doc,expected_modified):
    if str(doc.modified)!=str(expected_modified):frappe.throw('训练计划已变化，请刷新后重试。')

@business_whitelist(methods=['POST'])
@atomic
def update_plan(name,expected_modified,title,instructions,frequency,precautions,starts_on,ends_on=''):
    require_clinician();doc=read(name,lock=True);check_version(doc,expected_modified)
    if doc.status!='Draft' or not editable(doc):frappe.throw('仅计划建立人或管理员可修改草稿。',frappe.PermissionError)
    doc.update(values(title,instructions,frequency,precautions,starts_on,ends_on));doc.content_digest=plan_digest(doc)
    save(doc,'edit');log(doc,'Draft Updated');return get_plan(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def activate_plan(name,expected_modified,confirmed=False):
    require_clinician();doc=read(name,lock=True);check_version(doc,expected_modified)
    if not reviewer():frappe.throw('须由医生或临床复核人员确认训练计划。',frappe.PermissionError)
    if confirmed not in (True,1,'1'):frappe.throw('请确认已核对患者、就诊、训练内容及风险。')
    if doc.status!='Draft':frappe.throw('仅草稿可以确认。')
    doc.status='Active';doc.activated_by=frappe.session.user;doc.activated_at=now_datetime();save(doc,'activate');log(doc,'Activated')
    return get_plan(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def close_plan(name,expected_modified,reason):
    require_clinician();doc=read(name,lock=True);check_version(doc,expected_modified)
    if not reviewer():frappe.throw('须由医生或临床复核人员结束训练计划。',frappe.PermissionError)
    if doc.status!='Active':frappe.throw('仅进行中的计划可以结束。')
    doc.status='Closed';doc.closed_by=frappe.session.user;doc.closed_at=now_datetime();doc.close_reason=checked(text,reason,'结束原因',2000)
    save(doc,'close');log(doc,'Closed',doc.close_reason);return get_plan(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def add_record(name,reported_at,reporter,report,adverse_event,performed_on='',adverse_notes='',request_id=None,confirmed=False,correction_of='',correction_reason=''):
    require_clinician();doc=read(name,lock=True)
    if confirmed not in (True,1,'1'):frappe.throw('请确认已核对患者、反馈来源与实际内容。')
    if doc.status!='Active':frappe.throw('仅进行中的训练计划可以登记反馈。')
    if reporter not in ('Patient','Family','Observed','Other') or adverse_event not in ('Unknown','No','Yes'):frappe.throw('请选择实际反馈来源及不适情况。')
    if not reported_at:frappe.throw('请填写实际反馈时间。')
    at=get_datetime(reported_at);now=now_datetime()
    if at>now or at<get_datetime(doc.activated_at):frappe.throw('反馈时间须在计划确认之后且不能晚于现在。')
    performed=getdate(performed_on) if performed_on else None
    if performed and (performed>getdate(at) or performed<getdate(doc.starts_on) or (doc.ends_on and performed>getdate(doc.ends_on))):frappe.throw('报告的训练日期超出计划范围或晚于反馈时间。')
    report=checked(text,report,'实际反馈',8000);notes=checked(text,adverse_notes,'不适及处理',4000,True)
    if adverse_event=='Yes' and not notes:frappe.throw('请记录不适情况和已采取的处理。')
    correction_of=checked(text,correction_of,'原反馈编号',140,True)
    correction_reason=checked(text,correction_reason,'更正依据',2000,True)
    if bool(correction_of)!=bool(correction_reason):frappe.throw('更正反馈须同时选择原记录并填写更正依据。')
    if correction_of:
        original=frappe.db.get_value(RECORD,correction_of,['plan','patient','company','encounter_key'],as_dict=True)
        if not original or (original.plan,original.patient,original.company,original.encounter_key)!=(doc.name,doc.patient,doc.company,doc.encounter_key):
            frappe.throw('原反馈不属于当前计划。',frappe.PermissionError)
    key=request_key('home-training-record',request_id);sig=digest([doc.name,str(at),str(performed or ''),reporter,report,adverse_event,notes,correction_of,correction_reason])
    found=frappe.db.get_value(RECORD,{'request_key':key},['name','request_digest'],as_dict=True)
    if found:
        if found.request_digest!=sig:frappe.throw('同一请求编号不能用于不同反馈。')
        return get_plan(doc.name)
    record=frappe.get_doc(dict(doctype=RECORD,plan=doc.name,patient=doc.patient,company=doc.company,encounter_key=doc.encounter_key,
        reported_at=at,performed_on=performed,reporter=reporter,report=report,adverse_event=adverse_event,adverse_notes=notes,
        recorded_by=frappe.session.user,recorded_at=now,correction_of=correction_of or None,correction_reason=correction_reason or None,request_key=key,request_digest=sig))
    save(record,'record');log(doc,'Feedback Recorded');return get_plan(doc.name)
