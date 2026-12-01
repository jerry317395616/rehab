"""Explicitly consented external-alert outbox and private channel bindings."""
from rehab.function_access import business_whitelist
import json
from datetime import timedelta
import frappe
from frappe.utils import now_datetime
from rehab.alert_delivery_models import BINDING,DELIVERY,EVENT
from rehab.alert_delivery_rules import POLICY,channel,external_id,identity_key,due,confirmed as explicit_consent,delivery_operation
from rehab.alert_rules import canonical
from rehab.alert_sources import eligible,visible
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import text
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write

BATCH=50

def deny(message='没有该外部通知绑定的操作权限。'):frappe.throw(message,frappe.PermissionError)
def access():
    if not eligible(frappe.session.user):deny()
def save(doc,action):
    with delivery_operation(action):doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc
def event(doc,action,reason=''):
    save(frappe.get_doc(dict(doctype=EVENT,reference_type=doc.doctype,reference_name=doc.name,actor=frappe.session.user,
        action=action,event_time=now_datetime(),reason=reason)),'event')
def public(doc,include_company=True):
    result={k:doc.get(k) for k in ('name','recipient','channel','status','registered_at','consented_at','revoked_at','modified')}
    if include_company:result['company']=doc.company
    if doc.recipient==frappe.session.user and doc.status=='Pending Consent':result.update(consent=json.loads(doc.consent_json),consent_digest=doc.consent_digest)
    if doc.channel=='WeCom':from rehab.wecom_delivery import public_verification
    else:from rehab.wechat_service_api import public_verification
    result.update(public_verification(doc))
    return result
def binding(name,lock=False,allow_lost_scope=False):
    access();name=checked(text,name,'通知绑定编号')
    doc=frappe.get_doc(BINDING,name,for_update=lock)
    if doc.recipient!=frappe.session.user and not (is_manager() and _visible_link('Company',doc.company)):deny()
    if not allow_lost_scope and not _visible_link('Company',doc.company):deny('当前账号没有该机构权限。')
    return doc

@business_whitelist()
def get_options():
    access()
    from rehab.wecom_delivery import configuration
    config=configuration();ready=bool(config and _visible_link('Company',config.company))
    from rehab.wechat_service_api import configuration as service_configuration
    service=service_configuration();service_ready=bool(service and _visible_link('Company',service.company))
    from rehab.wechat_receipts import configuration as receipt_configuration
    receiver=receipt_configuration();receipt_ready=bool(receiver and _visible_link('Company',receiver.company))
    return dict(channels=[dict(value='WeChat Service Account',label='微信公众号（服务号）'),dict(value='WeCom',label='企业微信')],
        can_register=is_manager(),configured=ready or service_ready,status=('企业微信已配置，须由本人完成验证码验证。' if ready else '企业微信未启用或配置不可用。')+(' 微信公众号已配置，须由本人在微信中完成身份验证。' if service_ready else ' 微信公众号未启用或配置不可用。')+(' 平台回报接收已配置。' if receipt_ready else ' 平台回报接收未启用。')+' 仅尝试发送验证后产生的新预警，平台受理和投递回报不表示本人已读。',policy=POLICY,policy_digest=digest(POLICY))

@business_whitelist()
def get_bindings(company=None,page=1):
    access()
    try:page=int(page)
    except (ValueError,TypeError):frappe.throw('页码无效。')
    if not 1<=page<=10000:frappe.throw('页码无效。')
    filters={'recipient':frappe.session.user}
    if company:
        company=checked(text,company,'机构')
        if not _visible_link('Company',company):deny()
        filters['company']=company
        if is_manager():filters.pop('recipient')
    rows=frappe.get_all(BINDING,filters=filters,fields=['name'],order_by='creation desc,name desc',limit_start=(page-1)*30,limit_page_length=31)
    values=[]
    for row in rows[:30]:
        doc=frappe.get_doc(BINDING,row.name);allowed=_visible_link('Company',doc.company)
        if doc.recipient!=frappe.session.user and not (is_manager() and allowed):continue
        values.append(public(doc,allowed))
    return dict(bindings=values,page=page,has_more=len(rows)>30)

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def register(company,recipient,channel_type,provider_identity,verification_note,request_id):
    access();actor_lock()
    if not is_manager():deny('仅康复管理员可登记已核对的渠道账号。')
    company=checked(text,company,'机构');recipient=checked(text,recipient,'接收人');channel_type=checked(channel,channel_type)
    provider_identity=checked(external_id,provider_identity);verification_note=checked(text,verification_note,'账号核对依据',1000)
    if channel_type=='WeChat Service Account':
        from rehab.wechat_service_rules import openid
        provider_identity=checked(openid,provider_identity)
    if not _visible_link('Company',company) or not eligible(recipient) or not _visible_link('Company',company,recipient):deny('接收人须当前可访问该机构。')
    frappe.db.sql('select name from `tabCompany` where name=%s for update nowait',(company,))
    frappe.db.sql('select name from tabUser where name=%s for update nowait',(recipient,))
    key=request_key('alert-delivery-binding',request_id);payload=digest([company,recipient,channel_type,provider_identity,verification_note]);old=frappe.db.get_value(BINDING,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=payload:frappe.throw('同一登记请求不能改换账号或核对依据。')
        return dict(binding=public(frappe.get_doc(BINDING,old.name)),reused=True)
    active_key=digest([company,recipient,channel_type])
    if frappe.db.exists(BINDING,{'binding_key':active_key}):frappe.throw('该人员在此机构和渠道已有未撤回绑定。')
    external_key=digest(identity_key(company,channel_type,provider_identity))
    if frappe.db.exists(BINDING,{'external_active_key':external_key}):frappe.throw('该渠道账号已绑定其他人员，请先核对。')
    doc=save(frappe.get_doc(dict(doctype=BINDING,company=company,recipient=recipient,channel=channel_type,provider_identity=provider_identity,
        identity_digest=digest([channel_type,provider_identity]),binding_key=active_key,external_active_key=external_key,status='Pending Consent',verification_note=verification_note,
        registered_by=frappe.session.user,registered_at=now_datetime(),consent_json=canonical(POLICY),consent_digest=digest(POLICY),request_key=key,request_digest=payload)),'register')
    event(doc,'register','已登记核对依据，等待接收人本人同意。');return dict(binding=public(doc),reused=False)

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def confirm(name,expected_modified,policy_digest,confirmed=False):
    doc=binding(name,True);actor_lock();version(doc,expected_modified)
    if doc.recipient!=frappe.session.user:deny('须由接收人本人同意。')
    checked(explicit_consent,confirmed)
    if doc.status!='Pending Consent' or policy_digest!=doc.consent_digest:frappe.throw('通知同意说明或状态已变化，请重新读取。')
    doc.update(dict(status='Active',consented_at=now_datetime()));save(doc,'consent');event(doc,'consent','接收人本人同意；渠道配置仍须独立完成。')
    return dict(binding=public(doc),external_notifications_sent=False)

@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def revoke(name,expected_modified,reason):
    doc=binding(name,True,True);actor_lock();version(doc,expected_modified)
    if doc.recipient!=frappe.session.user and not (is_manager() and _visible_link('Company',doc.company)):deny()
    if doc.status not in ('Pending Consent','Active'):frappe.throw('绑定已撤回。')
    reason=checked(text,reason,'撤回说明',1000);doc.update(dict(status='Revoked',binding_key=None,external_active_key=None,revoked_by=frappe.session.user,revoked_at=now_datetime(),revoke_reason=reason))
    if doc.channel=='WeChat Service Account':doc.update(dict(oauth_state_hash=None,oauth_code_ciphertext=None,oauth_session_hash=None,oauth_status='Cancelled'))
    save(doc,'revoke')
    event(doc,'revoke','绑定已撤回；不再发送新的外部通知。');return dict(binding=public(doc,_visible_link('Company',doc.company)),external_notifications_sent=False)

def available():
    return frappe.db.table_exists(BINDING) and frappe.db.table_exists(DELIVERY) and frappe.db.table_exists(EVENT)

def binding_current(doc):
    return bool(doc.status=='Active' and eligible(doc.recipient) and eligible(doc.registered_by) and is_manager(doc.registered_by)
        and _visible_link('Company',doc.company,doc.recipient) and _visible_link('Company',doc.company,doc.registered_by))

def enqueue_one(alert,binding_doc,at):
    key=digest([binding_doc.name,alert.name])
    if frappe.db.exists(DELIVERY,{'delivery_key':key}):return None
    doc=save(frappe.get_doc(dict(doctype=DELIVERY,binding=binding_doc.name,alert=alert.name,company=alert.company,recipient=alert.recipient,
        channel=binding_doc.channel,delivery_key=key,status='Waiting Configuration',created_at=at,changed_at=at,attempts=0)),'queue')
    event(doc,'queue','已进入外部通知等待队列；尚未尝试发送。')
    if not binding_current(binding_doc) or not visible(alert.kind,alert.source_name,alert.recipient,alert):
        doc.update(dict(status='Suppressed',changed_at=at,outcome_code='SOURCE_PERMISSION'));save(doc,'suppress');event(doc,'suppress','当前来源权限不足，停止该次通知。')
    else:
        from rehab.admin_runtime import message_channel_allowed
        if not message_channel_allowed(alert,binding_doc.channel,at):
            doc.update(dict(status='Suppressed',changed_at=at,outcome_code='RULE_CHANNEL'));save(doc,'suppress');event(doc,'suppress','已审核消息规则未启用此外部渠道；原站内待办和原消息标识持续保留。')
    return doc

def queue_for_alert(alert):
    """Called after the real alert is inserted; each binding has an idempotent key."""
    if not available():return 0
    at=now_datetime();rows=frappe.get_all(BINDING,filters={'company':alert.company,'recipient':alert.recipient,'status':'Active'},fields=['name'],limit_page_length=BATCH+1)
    if len(rows)>BATCH:frappe.throw('通知绑定范围过大。')
    count=0
    for row in rows:
        b=frappe.get_doc(BINDING,row.name)
        if due(alert.status,alert.detected_at,b.consented_at,at) and enqueue_one(alert,b,at):count+=1
    return count

def safe_queue_for_alert(alert):
    # The original in-app alert is never lost because external queueing fails.
    if not available():return
    import uuid
    point='rehab_alert_delivery_'+uuid.uuid4().hex[:12];frappe.db.savepoint(point)
    try:queue_for_alert(alert)
    except Exception as error:
        frappe.db.rollback(save_point=point)
        frappe.log_error(title='外部通知队列待修复',message=type(error).__name__)

@business_whitelist()
def get_my_deliveries(page=1):
    access()
    try:page=int(page)
    except (ValueError,TypeError):frappe.throw('页码无效。')
    if not 1<=page<=10000:frappe.throw('页码无效。')
    rows=frappe.get_all(DELIVERY,filters={'recipient':frappe.session.user},fields=['name','alert','channel','status','created_at','changed_at'],order_by='creation desc,name desc',limit_start=(page-1)*30,limit_page_length=31)
    values=[]
    for row in rows[:30]:
        alert=frappe.get_doc('Rehab Alert',row.alert)
        if visible(alert.kind,alert.source_name,frappe.session.user,alert):values.append({k:row[k] for k in ('name','channel','status','created_at','changed_at')})
    from rehab.alert_dispatch_views import projections
    current=projections([v['name'] for v in values])
    values=[current[v['name']] for v in values if v['name'] in current]
    return dict(deliveries=values,page=page,has_more=len(rows)>30,provider_acceptance_is_not_delivery=True)

def tick():
    """Recover missed outbox rows and suppress expired/revoked ones; never send."""
    if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler or not available():return {'paused':True}
    if frappe.session.user!='Administrator':deny()
    at=now_datetime();cutoff=at-timedelta(days=7)
    rows=frappe.db.sql('''select a.name alert,b.name binding from `tabRehab Alert` a
        join `tabRehab Alert Delivery Binding` b on b.company=a.company and b.recipient=a.recipient
        where a.status in ('Open','Acknowledged') and b.status='Active' and b.consented_at<=a.detected_at
          and a.detected_at>=%s and a.detected_at<=%s
          and not exists (select 1 from `tabRehab Alert Delivery` d where d.alert=a.name and d.binding=b.name)
        order by a.detected_at,a.name,b.name limit %s''',(cutoff,at,BATCH),as_dict=True)
    queued=failed=suppressed=0
    for row in rows:
        try:
            alert=frappe.get_doc('Rehab Alert',row.alert,for_update=True);b=frappe.get_doc(BINDING,row.binding,for_update=True);at=now_datetime()
            made=False
            if b.status=='Active' and (b.company,b.recipient)==(alert.company,alert.recipient) and due(alert.status,alert.detected_at,b.consented_at,at):
                made=bool(enqueue_one(alert,b,at))
            frappe.db.commit();queued+=int(made)
        except Exception as error:
            frappe.db.rollback();failed+=1;frappe.log_error(title='外部通知队列恢复失败',message=type(error).__name__)
    rows=frappe.db.sql('''select d.name from `tabRehab Alert Delivery` d
        join `tabRehab Alert Delivery Binding` b on b.name=d.binding
        join `tabRehab Alert` a on a.name=d.alert
        where d.status='Waiting Configuration' and (b.status!='Active' or a.status not in ('Open','Acknowledged')
          or a.detected_at<%s) order by d.creation,d.name limit %s''',(cutoff,BATCH),as_dict=True)
    for row in rows:
        try:
            doc=frappe.get_doc(DELIVERY,row.name,for_update=True)
            changed=False
            if doc.status=='Waiting Configuration':
                doc.update(dict(status='Suppressed',changed_at=now_datetime(),outcome_code='NO_LONGER_ACTIVE'));save(doc,'suppress')
                event(doc,'suppress','绑定已撤回、预警已结束或等待期限已过；没有发送。');changed=True
            frappe.db.commit();suppressed+=int(changed)
        except Exception as error:
            frappe.db.rollback();failed+=1;frappe.log_error(title='外部通知过期处理失败',message=type(error).__name__)
    return dict(queued=queued,suppressed=suppressed,failed=failed,batch_limit=BATCH,external_notifications_sent=False)
