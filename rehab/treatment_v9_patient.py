"""Explicit patient-to-caregiver delegation of one arrival; patient ownership is never impersonated."""
from rehab.function_access import business_whitelist
import base64,io,json,secrets
from datetime import timedelta
import frappe
from frappe.utils import now_datetime,get_datetime,nowdate
from frappe.rate_limiter import rate_limit
from rehab.screening_api import atomic
from rehab.protocol_api import checked,request_key,version
from rehab.patient_portal_api import own,live,as_user,deny,patient_lock
from rehab.patient_portal_permissions import portal_account
from rehab.patient_portal_rules import text,canonical,digest,consent
from rehab.patient_service_sources import patient_source,task_view,task_source,may_issue
from rehab.patient_service_rules import visit_ready
from rehab import kiosk_api as K
from rehab.treatment_v9_patient_rules import DOCTYPE,PREFIX,POLICY,expiry,token,parse,token_hash
from rehab.treatment_v9_patient_models import controlled

def account():
    if not portal_account():deny('请使用医院已启用的患者服务门户账号。')

def principals(patient_user,caregiver,locked=False):
    if locked:
        for user in sorted({patient_user,caregiver}):
            rows=frappe.db.sql('select enabled,user_type from tabUser where name=%s for update nowait',(user,),as_dict=True)
            if not rows or not rows[0].enabled or rows[0].user_type!='Website User':deny('本人或代办账号已停用或职责改变。')
    if not portal_account(caregiver) or not portal_account(patient_user):deny('本人或代办账号已停用或职责改变。')

def _save(doc):
    with controlled():
        doc.insert(ignore_permissions=True,set_name=doc.name) if doc.is_new() else doc.save(ignore_permissions=True)
        frappe.get_doc(dict(doctype='Rehab Arrival Delegation Event',reference=doc.name,actor=frappe.session.user,
            action=doc.kind+' '+doc.status,event_time=now_datetime(),content_digest=doc.content_digest,
            detail=canonical(dict(status=doc.status,receipt=frappe.parse_json(doc.receipt_json) if doc.receipt_json else None,revoke_reason=doc.revoke_reason)))).insert(ignore_permissions=True)
    return doc

def _record(kind,grant,source,station,caregiver,end,content,key,payload,delegation=None,nonce=None,hash_value=None,name=None):
    return _save(frappe.get_doc(dict(doctype=DOCTYPE,__islocal=1,name=name,kind=kind,access=grant.name,patient=grant.patient,company=grant.company,
        treatment_task=source['task']['name'],patient_user=grant.portal_user,caregiver=caregiver,station=station.name,expires_at=end,
        status='Active' if kind=='Grant' else 'Issued',created_by=frappe.session.user,delegation=delegation,
        content_json=canonical(content),content_digest=digest(content),request_key=key,request_digest=payload,nonce=nonce,token_hash=hash_value)))

def _prior(key,payload):
    name=frappe.db.get_value(DOCTYPE,{'request_key':key},'name')
    if not name:return None
    doc=frappe.get_doc(DOCTYPE,name,for_update=True)
    if doc.created_by!=frappe.session.user or doc.request_digest!=payload:deny('原请求已用于其他代办内容。')
    return doc

def _source(grant,task,station,locked=False):
    person=live(grant,True,locked)
    if not grant.consented_at:deny('请患者本人先确认医院核验后的患者服务授权。')
    source=patient_source(grant,'task',task,locked)
    checked(visit_ready,source,now_datetime())
    station=K.active_station(frappe.get_doc('Rehab Checkin Station',station,for_update=locked))
    if station.company!=grant.company:deny('终端不属于本患者授权机构。')
    delegated=task_source(task,grant.patient,grant.company,station.created_by,locked)
    if not may_issue(grant,delegated,station.created_by) or digest(source)!=digest(delegated):deny('终端的当前患者范围或医嘱来源不一致。')
    # Additional current treatment admission and pause gates remain authoritative.
    from rehab.treatment_v9_checkin import task_context,_ready
    with as_user(station.created_by):
        doc,order,_=task_context(task,locked)
        if locked:_ready(doc,order)
        else:
            # The fresh-authority connection must remain read-only; re-acquiring
            # the writer's own Patient lock would deadlock its final scope check.
            from rehab.discharge_status import assert_schedulable
            from rehab.treatment_hold_api import assert_allowed,replan_required
            assert_schedulable(order,lock=False);assert_allowed(order,doc.assigned_to,doc.name,lock=False)
            if replan_required(order,doc,lock=False):deny('暂停跨越原定治疗时间，请先重新安排。')
    return person,source,station

def _live(doc,role='',locked=False):
    if doc.kind!='Grant':deny()
    if role=='patient' and doc.patient_user!=frappe.session.user:deny()
    if role=='caregiver' and doc.caregiver!=frappe.session.user:deny()
    principals(doc.patient_user,doc.caregiver,locked)
    if doc.status!='Active' or get_datetime(doc.expires_at)<=now_datetime():deny('代办授权已撤回或到期。')
    grant=frappe.get_doc('Rehab Patient Access',doc.access,for_update=locked)
    if grant.portal_user!=doc.patient_user or (grant.patient,grant.company)!=(doc.patient,doc.company):deny()
    person,source,station=_source(grant,doc.treatment_task,doc.station,locked)
    content=json.loads(doc.content_json)
    if content['source_digest']!=digest(source) or content['station_digest']!=digest(K.station_snapshot(station)) or content['policy_digest']!=digest(POLICY):deny('原预约、授权规则或终端已变化，请患者本人重新授权。')
    return grant,person,source,station

def _public(doc,person=None):
    appointment=frappe.db.get_value('Rehab Treatment Task',doc.treatment_task,['starts_at','therapy_type'],as_dict=True)
    return dict(name=doc.name,kind=doc.kind,status=doc.status,modified=str(doc.modified),expires_at=str(doc.expires_at),
        patient_name=person.patient_name if person else None,caregiver_name=frappe.db.get_value('User',doc.caregiver,'full_name') or '照护者姓名待核对',
        patient_user_name=frappe.db.get_value('User',doc.patient_user,'full_name') or '患者本人',identity='Caregiver',
        company=doc.company,task=doc.treatment_task,station=doc.station,starts_at=str(appointment.starts_at),therapy_type=appointment.therapy_type,administrative_only=True)

def _fresh(doc,role=''):
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():_live(doc,role)

@business_whitelist(methods=['POST'])
def get_portal():
    account()
    from rehab.patient_portal_api import get_portal as original
    result=original();result['delegations']=[];result['issued_delegations']=[]
    names=frappe.get_all(DOCTYPE,filters={'kind':'Grant','status':'Active','expires_at':['>=',nowdate()+' 00:00:00']},or_filters={'caregiver':frappe.session.user,'patient_user':frappe.session.user},pluck='name',limit_page_length=101)
    if len(names)>100:frappe.throw('当日代办授权过多，请联系医院核对。')
    for name in names:
        doc=frappe.get_doc(DOCTYPE,name);messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            _,person,_,_=_live(doc)
            value=_public(doc,person)
            result['issued_delegations' if doc.patient_user==frappe.session.user else 'delegations'].append(value)
        except (frappe.PermissionError,frappe.ValidationError):
            if doc.patient_user==frappe.session.user:result['issued_delegations'].append(dict(name=doc.name,status='Unavailable',modified=str(doc.modified),caregiver_name=frappe.db.get_value('User',doc.caregiver,'full_name') or '照护者',can_revoke=True))
        finally:frappe.local.message_log=messages
    return result

@business_whitelist(methods=['POST'])
def get_options(name,delegated=False,page=1,terminal_page=1,station_search=''):
    account()
    if delegated in (True,1,'1'):
        doc=frappe.get_doc(DOCTYPE,checked(text,name,'代办授权'))
        _,person,source,station=_live(doc,'caregiver')
        from rehab.treatment_v9_checkin import state
        with as_user(station.created_by):arrival=state(frappe.get_doc('Rehab Treatment Task',doc.treatment_task))
        return dict(identity=_public(doc,person),tasks=[dict(task_view(source),location=station.location,arrival={k:arrival.get(k) for k in ('status','label','queue_number','actual_at')})],stations=[dict(name=station.name,title=station.title,location=station.location)],
            policy=POLICY['text'],policy_digest=digest(POLICY),arrival={k:arrival.get(k) for k in ('status','queue_number','actual_at')},administrative_only=True)
    from rehab.arrival_pass_api import get_options as original
    result=original(name,page_number=page,station_page=terminal_page,station_search=station_search)
    grant,_=own(name);visible=[];unavailable=0
    from rehab.treatment_v9_checkin import state
    for row in result['tasks']:
        messages=list(getattr(frappe.local,'message_log',[]) or [])
        try:
            source=patient_source(grant,'task',row['name'])
            with as_user(grant.granted_by):arrival=state(frappe.get_doc('Rehab Treatment Task',row['name']))
            visible.append(dict(task_view(source),arrival={k:arrival.get(k) for k in ('status','label','queue_number','actual_at')}))
        except (frappe.PermissionError,frappe.ValidationError):unavailable+=1
        finally:frappe.local.message_log=messages
    result.update(tasks=visible,unavailable_task_count=unavailable,delegation_policy=POLICY)
    return result

@business_whitelist(methods=['POST'])
@rate_limit(limit=20,seconds=60,user_based=True,ip_based=False)
def preview_delegation(name,treatment_task,station,caregiver,expires_at):
    account();grant,person=own(name)
    caregiver=checked(text,caregiver,'照护者账号')
    if caregiver==frappe.session.user or not portal_account(caregiver):deny('请选择另一位已启用的患者服务门户账号，不能授权院内工作人员账号。')
    _,source,target=_source(grant,treatment_task,station)
    end=checked(expiry,expires_at,now_datetime(),source['task']['starts_at'],source['task']['ends_at'])
    return dict(patient_name=person.patient_name,caregiver_name=frappe.db.get_value('User',caregiver,'full_name') or '姓名未登记',
        task=task_view(source),station=target.location,expires_at=str(end),policy=POLICY['text'],policy_digest=digest(POLICY),
        preview_digest=digest([grant.name,source,K.station_snapshot(target),caregiver,str(end),POLICY]),administrative_only=True)

@business_whitelist(methods=['POST'])
@atomic
def create_delegation(name,treatment_task,station,caregiver,expires_at,preview_digest,request_id,confirmed=False):
    account();patient_lock();checked(consent,confirmed);grant,_=own(name,True,True)
    payload=digest([name,treatment_task,station,caregiver,expires_at,preview_digest]);key=request_key('arrival-delegate',request_id)
    old=_prior(key,payload)
    if old:
        _,person,_,_=_live(old,'patient');return dict(_public(old,person),reused=True)
    check=preview_delegation(name,treatment_task,station,caregiver,expires_at)
    if check['preview_digest']!=preview_digest:deny('预约或授权范围已变化，请重新核对。')
    principals(grant.portal_user,caregiver,True)
    person,source,target=_source(grant,treatment_task,station,True)
    end=checked(expiry,expires_at,now_datetime(),source['task']['starts_at'],source['task']['ends_at'])
    existing=frappe.get_all(DOCTYPE,filters={'kind':'Grant','access':name,'caregiver':caregiver,'treatment_task':treatment_task,'status':'Active'},pluck='name',limit_page_length=101)
    if len(existing)>100:frappe.throw('原授权超过核对范围。')
    for identifier in existing:
        prior=frappe.get_doc(DOCTYPE,identifier,for_update=True);prior.status='Revoked';prior.revoked_at=now_datetime();prior.revoke_reason='本人重新授权同一预约，以新范围替代';_save(prior)
    doc=_record('Grant',grant,source,target,caregiver,end,dict(source_digest=digest(source),station_digest=digest(K.station_snapshot(target)),policy_digest=digest(POLICY),policy=POLICY,patient_confirmed_at=str(now_datetime())),key,payload)
    _fresh(doc,'patient')
    return _public(doc,person)

@business_whitelist(methods=['POST'])
@atomic
def revoke_delegation(name,expected_modified,reason):
    account();patient_lock();doc=frappe.get_doc(DOCTYPE,checked(text,name,'代办授权'),for_update=True)
    if doc.kind!='Grant' or doc.patient_user!=frappe.session.user:deny()
    # Revocation remains available after source changes; it only narrows access.
    version(doc,expected_modified)
    if doc.status!='Active':frappe.throw('原授权已撤回。')
    doc.status='Revoked';doc.revoked_at=now_datetime();doc.revoke_reason=checked(text,reason,'撤回原因',1000);_save(doc)
    return dict(name=doc.name,status='Revoked',arrival_changed=False)

def _pass_value(doc):
    return checked(token,frappe.local.conf.get('encryption_key'),doc.nonce,[frappe.local.site,doc.name,doc.delegation,doc.content_digest,str(doc.expires_at)])

def _pass_result(doc):
    parent=frappe.get_doc(DOCTYPE,doc.delegation)
    _,person,source,station=_live(parent,'caregiver')
    if doc.created_by!=frappe.session.user or doc.status!='Issued' or get_datetime(doc.expires_at)<=now_datetime():deny('代办到诊码已失效，请重新生成。')
    import pyqrcode
    value=_pass_value(doc);buffer=io.BytesIO();pyqrcode.create(value).png(buffer,scale=6,quiet_zone=4)
    return dict(name=doc.name,identity=_public(parent,person),qr_image='data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode(),task=task_view(source),station=dict(title=station.title,location=station.location),valid_for_seconds=max(0,int((get_datetime(doc.expires_at)-now_datetime()).total_seconds())),administrative_only=True)

@business_whitelist(methods=['POST'])
@rate_limit(limit=20,seconds=60,user_based=True,ip_based=False)
@atomic
def create_pass(name,request_id,confirmed=False):
    account();patient_lock();checked(consent,confirmed)
    parent=frappe.get_doc(DOCTYPE,checked(text,name,'代办授权'),for_update=True)
    grant,_,source,station=_live(parent,'caregiver',True)
    key=request_key('delegated-pass',request_id);payload=digest([name,parent.content_digest]);old=_prior(key,payload)
    if old:return dict(_pass_result(old),reused=True)
    prior_names=frappe.get_all(DOCTYPE,filters={'kind':'Pass','delegation':name,'status':'Issued'},pluck='name',limit_page_length=101)
    if len(prior_names)>100:frappe.throw('原到诊码超过核对范围。')
    for identifier in prior_names:
        prior=frappe.get_doc(DOCTYPE,identifier,for_update=True);prior.status='Replaced';_save(prior)
    expiry_at=min(get_datetime(parent.expires_at),now_datetime()+timedelta(seconds=120));identifier=frappe.generate_hash(length=20);nonce=secrets.token_hex(32)
    content=dict(delegation_digest=parent.content_digest,source_digest=digest(source),station_digest=digest(K.station_snapshot(station)),caregiver_confirmed_at=str(now_datetime()))
    raw=checked(token,frappe.local.conf.get('encryption_key'),nonce,[frappe.local.site,identifier,parent.name,digest(content),str(expiry_at)])
    doc=_record('Pass',grant,source,station,parent.caregiver,expiry_at,content,key,payload,parent.name,nonce,token_hash(raw),identifier)
    _fresh(parent,'caregiver')
    return _pass_result(doc)

@business_whitelist(methods=['POST'])
def pass_state(name):
    account();doc=frappe.get_doc(DOCTYPE,checked(text,name,'代办到诊码'))
    if doc.kind!='Pass' or doc.created_by!=frappe.session.user:deny()
    parent=frappe.get_doc(DOCTYPE,doc.delegation);_live(parent,'caregiver')
    return dict(active=doc.status=='Issued' and get_datetime(doc.expires_at)>now_datetime(),status=doc.status)

def _kiosk_scope(value,locked=False):
    value=checked(parse,value);station=K.station_for_user(locked)
    name=frappe.db.get_value(DOCTYPE,{'kind':'Pass','station':station.name,'token_hash':token_hash(value)},'name')
    if not name:deny('当前终端没有此代办到诊凭证。')
    doc=frappe.get_doc(DOCTYPE,name,for_update=locked);parent=frappe.get_doc(DOCTYPE,doc.delegation,for_update=locked)
    grant,person,source,target=_live(parent,locked=locked)
    if doc.caregiver!=parent.caregiver or doc.created_by!=parent.caregiver or doc.station!=target.name or not secrets.compare_digest(_pass_value(doc),value):deny()
    if doc.status not in ('Issued','Redeemed') or get_datetime(doc.expires_at)<=now_datetime():deny('代办到诊码已失效，请照护者重新获取。')
    if json.loads(doc.content_json)['delegation_digest']!=parent.content_digest:deny()
    return doc,parent,grant,person,source,station

def _receipt(doc,parent,person,station):
    from rehab.treatment_v9_checkin import task_context,state
    from rehab.treatment_v9_scheduling_rules import mask_name
    with as_user(station.created_by):
        task,_,_=task_context(parent.treatment_task);arrival=state(task)
    return dict(patient_name=mask_name(person.patient_name),identity='Caregiver',caregiver_name=frappe.db.get_value('User',parent.caregiver,'full_name') or '照护者',starts_at=str(task.starts_at),ends_at=str(task.ends_at),location=station.location,
        arrival={k:arrival.get(k) for k in ('status','label','queue_number','actual_at')},reused=arrival['status'] not in ('Not Arrived','Cancelled','Stale'),
        staff_access=False,administrative_only=True)

def kiosk_preview(value):
    doc,parent,_,person,source,station=_kiosk_scope(value)
    result=_receipt(doc,parent,person,station)
    return dict(result,ready=not result['reused'],preview_digest=digest([doc.name,parent.content_digest,source,K.station_snapshot(station)]),valid_for_seconds=max(0,int((get_datetime(doc.expires_at)-now_datetime()).total_seconds())))

def kiosk_confirm(value,preview_digest,request_id,confirmed=False):
    checked(consent,confirmed);request_key('delegated-kiosk',request_id)
    doc,parent,_,person,source,station=_kiosk_scope(value,True)
    if preview_digest!=digest([doc.name,parent.content_digest,source,K.station_snapshot(station)]):deny('代办范围或预约已变化，请重新核对。')
    from rehab.treatment_v9_checkin import task_context,state,_create,_save_value,_ready
    processor=frappe.session.user;created=False
    with as_user(station.created_by):
        task,order,encounter=task_context(parent.treatment_task,True);_ready(task,order);arrival=state(task)
        if arrival['status'] in ('Cancelled','Stale'):frappe.throw('原到达或预约需要导诊人员核对，不能自动恢复。')
        if arrival['status']=='Not Arrived':
            ledger=_create(task,encounter,dict(actual_at=str(now_datetime()),method='Patient delegated caregiver',reason='患者本人明确授权的单任务行政到达'))
            created=True
            content=json.loads(ledger.content_json);content.update(processed_by=processor,caregiver=parent.caregiver,patient_consent=parent.name,delegation_pass=doc.name,patient_consented_at=json.loads(parent.content_json)['patient_confirmed_at'])
            _save_value(ledger,content,'Delegated Arrival','真实终端操作者 '+processor+'；患者本人授权 '+parent.name)
    if doc.status=='Issued':
        doc.status='Redeemed';doc.receipt_json=canonical(dict(processed_by=processor,request=request_id,at=str(now_datetime())));_save(doc)
    _fresh(parent)
    return dict(_receipt(doc,parent,person,station),reused=not created)
