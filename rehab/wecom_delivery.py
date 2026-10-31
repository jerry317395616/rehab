"""Explicitly verified WeCom recipients and a one-attempt external outbox.

No provider credentials or receiver identifiers are projected to the browser.
Accepted is provider acceptance, never delivery/read confirmation.
"""
import hmac
import json
import secrets
import time
from datetime import timedelta
import frappe
from frappe.config import get_site_config
from frappe.utils import now_datetime,get_datetime
from rehab.alert_delivery_models import BINDING,DELIVERY
from rehab.alert_delivery_api import binding,public,save,event,binding_current,deny,available
from rehab.alert_delivery_rules import due,confirmed
from rehab.alert_sources import visible
from rehab.protocol_api import actor_lock,version,checked
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write
from rehab.wecom_rules import profile,ConfigurationError,code_hash,message,Result
from rehab import wecom_transport
from rehab.alert_dispatch import serialized,run_batch

VERIFICATION_FIELDS={'verification_profile','verified_at','challenge_id','challenge_hash','challenge_ciphertext','challenge_requested_at','challenge_expires_at','challenge_attempts','challenge_status'}


def configuration():
    # Re-read the private server configuration, including during a long-lived job.
    conf=get_site_config(cached=False)
    if conf.get('maintenance_mode') or conf.get('pause_scheduler'):return None
    try:return profile(conf.get('rehab_wecom'),frappe.local.site)
    except ConfigurationError:return None


def verified(doc,config):
    return bool(config and doc.status=='Active' and doc.company==config.company and doc.channel=='WeCom' and doc.verified_at and
        doc.challenge_status=='Verified' and doc.verification_profile==config.fingerprint)


def public_verification(doc):
    config=configuration();owner=doc.recipient==frappe.session.user
    ready=bool(config and config.company==doc.company and doc.channel=='WeCom')
    state=doc.challenge_status
    if state and config and doc.verification_profile and doc.verification_profile!=config.fingerprint:state='Configuration Changed'
    if state in ('Queued','Accepted') and doc.challenge_expires_at and get_datetime(doc.challenge_expires_at)<=now_datetime():state='Expired'
    return dict(channel_ready=ready,account_verified=verified(doc,config),verified_at=doc.verified_at if verified(doc,config) else None,
        can_verify=bool(owner and ready and doc.status=='Active' and _company_visible(doc.company)),verification_status=state if owner else None,
        verification_expires_at=doc.challenge_expires_at if owner else None)


def _company_visible(company):
    from rehab.assessment_api import _visible_link
    return _visible_link('Company',company)


def validate_verification(doc,old,action):
    if doc.status!='Active' or old.status!='Active' or doc.channel!='WeCom':deny('仅有效企业微信绑定可验证。')
    private={'verification_profile','challenge_id','challenge_hash','challenge_requested_at','challenge_expires_at'}
    if action=='challenge':
        if doc.recipient!=frappe.session.user or doc.challenge_status!='Queued' or doc.verified_at or doc.challenge_attempts or not all(doc.get(k) for k in private|{'challenge_ciphertext'}):deny()
    else:
        if any(str(doc.get(k) or '')!=str(old.get(k) or '') for k in private-{'challenge_hash'}):deny('验证来源不能改换。')
        if action=='challenge_send':
            if frappe.session.user!='Administrator' or old.challenge_status!='Queued' or doc.challenge_status!='Sending' or doc.challenge_ciphertext:deny()
        elif action=='challenge_result':
            if frappe.session.user!='Administrator' or old.challenge_status!='Sending' or doc.challenge_status not in ('Accepted','Unknown','Failed'):deny()
        elif action=='challenge_verify':
            if doc.recipient!=frappe.session.user or old.challenge_status!='Accepted' or doc.challenge_status not in ('Accepted','Failed','Verified') or doc.challenge_attempts!=old.challenge_attempts+1 or doc.challenge_attempts>5:deny()
            if doc.challenge_status=='Verified' and (not doc.verified_at or doc.challenge_hash):deny()
        if action!='challenge_verify' and (doc.verified_at!=old.verified_at or doc.challenge_attempts!=old.challenge_attempts or doc.challenge_hash!=old.challenge_hash):deny()


def current_binding(name,config,require_verified=False):
    """A separate real connection defeats stale permission snapshots/caches."""
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():
        doc=frappe.get_doc(BINDING,name)
        ok=binding_current(doc) and config and doc.channel=='WeCom' and doc.company==config.company
        return bool(ok and (not require_verified or verified(doc,config)))


@frappe.whitelist(methods=['POST'])
@atomic
@controlled_write
def request_verification(name,expected_modified,confirmed_send=False):
    actor_lock();doc=binding(name,True);version(doc,expected_modified);checked(confirmed,confirmed_send)
    config=configuration()
    if doc.recipient!=frappe.session.user or doc.status!='Active' or not current_binding(doc.name,config):deny('请由本人在已配置的企业微信绑定中发起验证。')
    at=now_datetime()
    if doc.challenge_requested_at and (at-get_datetime(doc.challenge_requested_at)).total_seconds()<60:frappe.throw('请至少间隔60秒后再申请验证码。')
    # Re-verification cancels the previous code and previous account proof.
    from frappe.utils.password import encrypt
    code=f'{secrets.randbelow(1000000):06d}';challenge=secrets.token_hex(16)
    hashed=code_hash(frappe.conf.encryption_key,doc.name,challenge,code)
    doc.update(dict(verification_profile=config.fingerprint,verified_at=None,challenge_id=challenge,challenge_hash=hashed,
        challenge_ciphertext=encrypt(code),challenge_requested_at=at,challenge_expires_at=at+timedelta(minutes=5),challenge_attempts=0,challenge_status='Queued'))
    save(doc,'challenge');event(doc,'challenge','接收人本人要求向已登记企业微信账号发送一次验证码。')
    # Only the Administrator scheduler consumes committed requests; never run a
    # worker with privileges borrowed from the interactive request's user.
    return dict(binding=public(doc),note='验证请求已登记，等待定时任务发送。请稍后刷新查看状态，验证码不从网页返回。')


@frappe.whitelist(methods=['POST'])
@atomic
@controlled_write
def verify_code(name,expected_modified,code):
    actor_lock();doc=binding(name,True);version(doc,expected_modified);config=configuration();at=now_datetime()
    if doc.recipient!=frappe.session.user or not current_binding(doc.name,config):deny()
    if doc.challenge_status!='Accepted' or doc.verification_profile!=config.fingerprint or not doc.challenge_expires_at or get_datetime(doc.challenge_expires_at)<=at or doc.challenge_attempts>=5:frappe.throw('验证码已过期、不可用或尝试次数已达上限，请重新申请。')
    valid=isinstance(code,str) and len(code)==6 and code.isascii() and code.isdigit()
    matches=valid and hmac.compare_digest(doc.challenge_hash or '',code_hash(frappe.conf.encryption_key,doc.name,doc.challenge_id,code))
    doc.challenge_attempts+=1
    if matches:doc.update(dict(verified_at=at,challenge_hash=None,challenge_status='Verified'))
    elif doc.challenge_attempts>=5:doc.update(dict(challenge_hash=None,challenge_status='Failed'))
    # Return an ordinary result so wrong attempts are committed rather than rolled back.
    save(doc,'challenge_verify');event(doc,'challenge_verify','本人完成渠道验证。' if matches else '验证码校验未通过，已记录本次尝试。')
    return dict(binding=public(doc),verified=bool(matches),attempts_remaining=5-doc.challenge_attempts)


def provider_send(config,payload):
    key='rehab-wecom-token:'+config.fingerprint
    cached=frappe.cache.get_value(key)
    if not isinstance(cached,str):
        obtained=wecom_transport.token(config)
        if not obtained:return Result('Failed','TOKEN_UNAVAILABLE')
        cached,ttl=obtained;frappe.cache.set_value(key,cached,expires_in_sec=ttl)
    result=wecom_transport.send(cached,payload)
    # A provider explicitly rejecting a token does not authorize a second POST.
    if result.code in ('PROVIDER_40014','PROVIDER_42001'):frappe.cache.delete_value(key)
    return result


def send_challenge(name,challenge_id):
    if frappe.session.user!='Administrator':deny()
    try:
        doc=frappe.get_doc(BINDING,name,for_update=True);config=configuration()
        if doc.challenge_id!=challenge_id or doc.challenge_status!='Queued':frappe.db.rollback();return
        if not current_binding(name,config) or config.fingerprint!=doc.verification_profile or get_datetime(doc.challenge_expires_at)<=now_datetime():frappe.db.rollback();return
        from frappe.utils.password import decrypt
        code=decrypt(doc.challenge_ciphertext);payload=message(config,doc.provider_identity,code=code)
        doc.update(dict(challenge_ciphertext=None,challenge_status='Sending'));save(doc,'challenge_send');event(doc,'challenge_send','即将尝试一次渠道验证通知。');frappe.db.commit()
        doc=frappe.get_doc(BINDING,name,for_update=True)
        if doc.challenge_id!=challenge_id or doc.challenge_status!='Sending':frappe.db.rollback();return
        if not current_binding(name,config) or configuration()!=config or config.fingerprint!=doc.verification_profile or get_datetime(doc.challenge_expires_at)<=now_datetime():
            result=Result('Failed','AUTHORITY_CHANGED')
        else:result=provider_send(config,payload)
        doc.challenge_status=result.status;save(doc,'challenge_result');event(doc,'challenge_result',result.code);frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        # A committed Sending claim stays non-retryable, even if result persistence fails.
        frappe.log_error(title='企业微信验证状态待核对',message='验证任务未正常结束；没有自动重发。')


def source_current(doc,config,binding_verified=verified):
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():
        b=frappe.get_doc(BINDING,doc.binding);a=frappe.get_doc('Rehab Alert',doc.alert)
        allowed=bool((doc.company,doc.recipient,doc.channel)==(b.company,b.recipient,b.channel) and
            (a.company,a.recipient)==(b.company,b.recipient) and binding_current(b) and binding_verified(b,config) and
            due(a.status,a.detected_at,b.consented_at,now_datetime()) and
            get_datetime(a.detected_at)>=get_datetime(b.verified_at) and visible(a.kind,a.source_name,a.recipient,a))
        if not allowed:return False
        from rehab.alert_api import as_user,scoped,recipients,source_facts
        from rehab.alert_rules import normalize,delivery_recipient_allowed,same_occurrence
        from rehab.alert_sources import eligible
        rule=frappe.get_doc('Rehab Alert Rule',a.rule)
        if rule.status!='Enabled' or rule.rule_digest!=a.rule_digest or rule.company!=a.company or not eligible(rule.created_by) or not visible(a.kind,a.source_name,rule.created_by,a):return False
        source=frappe.get_doc(a.source_doctype,a.source_name)
        try:
            rules=normalize(rule.rule_json)
            parent=frappe.get_doc('Rehab Alert',a.escalated_from).as_dict() if a.escalated_from else None
        except (ValueError,TypeError,KeyError,frappe.DoesNotExistError):return False
        with as_user(rule.created_by):
            return bool(scoped(rule,rules,source,now_datetime()) and same_occurrence(a.kind,a.facts_json,source_facts(source)) and (not parent or same_occurrence(a.kind,parent['facts_json'],source_facts(source))) and delivery_recipient_allowed(rules,a.as_dict(),parent,recipients(rule,rules,source),now_datetime()))


def lock_delivery_context(name):
    """Match scanner order: rule, original alert, escalation, source."""
    identity=frappe.db.get_value('Rehab Alert',name,['rule','escalated_from'],as_dict=True)
    if not identity:frappe.throw('预警已不存在，不能发送。')
    frappe.get_doc('Rehab Alert Rule',identity.rule,for_update=True)
    if identity.escalated_from:frappe.get_doc('Rehab Alert',identity.escalated_from,for_update=True)
    alert=frappe.get_doc('Rehab Alert',name,for_update=True)
    if (alert.rule,alert.escalated_from or None)!=(identity.rule,identity.escalated_from or None):frappe.throw('预警来源关系已变化，不能发送。')
    frappe.get_doc(alert.source_doctype,alert.source_name,for_update=True)
    return alert


def deliver(name):
    """Dedicated scheduler transaction. A persisted Sending claim is never retried."""
    if frappe.session.user!='Administrator':deny()
    doc=frappe.get_doc(DELIVERY,name,for_update=True);config=configuration()
    if doc.status!='Waiting Configuration' or doc.channel!='WeCom' or not config or doc.company!=config.company:frappe.db.rollback();return 'waiting'
    b=frappe.get_doc(BINDING,doc.binding,for_update=True)
    if not verified(b,config):frappe.db.rollback();return 'waiting'
    if not source_current(doc,config):
        doc.update(dict(status='Suppressed',changed_at=now_datetime(),outcome_code='SOURCE_PERMISSION_OR_PRE_VERIFICATION'));save(doc,'suppress');event(doc,'suppress','来源已变化或预警早于本次本人渠道验证；没有发送。');frappe.db.commit();return 'suppressed'
    payload=message(config,b.provider_identity,reference=doc.delivery_key[:16]);attempt=secrets.token_hex(16)
    doc.update(dict(status='Sending',attempts=1,attempt_id=attempt,verification_profile=config.fingerprint,changed_at=now_datetime()));save(doc,'claim');event(doc,'claim','登记唯一发送尝试；后续不自动重发。');frappe.db.commit()
    # Serialize withdrawal/resolution against the final check and bounded provider call.
    doc=frappe.get_doc(DELIVERY,name,for_update=True);frappe.get_doc(BINDING,doc.binding,for_update=True);alert=lock_delivery_context(doc.alert)
    if doc.status!='Sending' or doc.attempt_id!=attempt:frappe.db.rollback();return 'changed'
    result=provider_send(config,payload) if configuration()==config and source_current(doc,config) else Result('Suppressed','AUTHORITY_CHANGED')
    doc.update(dict(status=result.status,outcome_code=result.code,provider_message_id=result.message_id or None,changed_at=now_datetime()));save(doc,'finish');event(doc,'finish',result.code);frappe.db.commit()
    return result.status


def recover_uncertain():
    """Retain abandoned claims as unknown; this operation never sends anything."""
    cutoff=now_datetime()-timedelta(minutes=2)
    for row in frappe.get_all(DELIVERY,filters={'channel':'WeCom','status':'Sending','changed_at':['<',cutoff]},fields=['name'],limit_page_length=5):
        try:
            doc=frappe.get_doc(DELIVERY,row.name,for_update=True)
            if doc.status=='Sending' and get_datetime(doc.changed_at)<cutoff:
                doc.update(dict(status='Unknown',outcome_code='ABANDONED_ATTEMPT',changed_at=now_datetime()));save(doc,'finish');event(doc,'finish','发送尝试未正常结束，结果不明；没有自动重发。')
            frappe.db.commit()
        except Exception:frappe.db.rollback()
    for row in frappe.get_all(BINDING,filters={'channel':'WeCom','status':'Active','challenge_status':'Sending','challenge_requested_at':['<',cutoff]},fields=['name'],limit_page_length=5):
        try:
            doc=frappe.get_doc(BINDING,row.name,for_update=True)
            if doc.status=='Active' and doc.challenge_status=='Sending' and get_datetime(doc.challenge_requested_at)<cutoff:
                doc.challenge_status='Unknown';save(doc,'challenge_result');event(doc,'challenge_result','验证发送尝试未正常结束，结果不明；没有自动重发。')
            frappe.db.commit()
        except Exception:frappe.db.rollback()


@serialized('WeCom')
def tick():
    if frappe.session.user!='Administrator':deny()
    conf=get_site_config(cached=False)
    if not available() or conf.get('maintenance_mode') or conf.get('pause_scheduler'):return {'enabled':False,'attempted':0}
    recover_uncertain()
    config=configuration()
    if not config:return {'enabled':False,'attempted':0}
    verifications=frappe.get_all(BINDING,filters={'channel':'WeCom','company':config.company,'verification_profile':config.fingerprint,'status':'Active','challenge_status':'Queued','challenge_expires_at':['>',now_datetime()]},fields=['name','challenge_id'],order_by='challenge_requested_at,name',limit_page_length=5)
    deliveries=frappe.db.sql('''select d.name from `tabRehab Alert Delivery` d
        join `tabRehab Alert Delivery Binding` b on b.name=d.binding
        where d.channel='WeCom' and d.status='Waiting Configuration' and d.company=%s
          and b.status='Active' and b.challenge_status='Verified' and b.verified_at is not null
          and b.verification_profile=%s order by d.created_at,d.name limit 5''',(config.company,config.fingerprint),as_dict=True)
    return run_batch('WeCom',deliveries,verifications,configuration,deliver,lambda row:send_challenge(row.name,row.challenge_id))
