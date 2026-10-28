"""Same-session, single-use OAuth proof and consented service-account outbox."""
import hmac,re,secrets,time
from datetime import timedelta
import frappe
from frappe.config import get_site_config
from frappe.utils import now_datetime,get_datetime
from rehab.alert_delivery_models import BINDING,DELIVERY
from rehab.alert_delivery_api import binding,public,save,event,binding_current,deny,available
from rehab.alert_delivery_rules import confirmed
from rehab.assessment_rules import digest
from rehab.protocol_api import actor_lock,version,checked
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write
from rehab.wechat_service_rules import CHANNEL,CALLBACK,profile,openid,state,session_hash,authorization_url,message
from rehab.wecom_rules import ConfigurationError,Result
from rehab import wechat_service_transport as transport

OAUTH_FIELDS={'verification_profile','verified_at','oauth_state_hash','oauth_session_hash','oauth_requested_at','oauth_expires_at','oauth_status','oauth_code_ciphertext','oauth_attempt_id'}


def configuration():
    conf=get_site_config(cached=False)
    if conf.get('maintenance_mode') or conf.get('pause_scheduler'):return None
    try:return profile(conf.get('rehab_wechat_service'),frappe.local.site)
    except ConfigurationError:return None


def verified(doc,config):
    return bool(config and doc.status=='Active' and doc.channel==CHANNEL and doc.company==config.company and
        doc.verification_profile==config.fingerprint and doc.oauth_status=='Verified' and doc.verified_at)


def public_verification(doc):
    config=configuration();owner=doc.recipient==frappe.session.user;ready=bool(config and config.company==doc.company and doc.channel==CHANNEL)
    status=doc.oauth_status
    if status and config and doc.verification_profile and doc.verification_profile!=config.fingerprint:status='Configuration Changed'
    if status in ('Pending','Queued') and doc.oauth_expires_at and get_datetime(doc.oauth_expires_at)<=now_datetime():status='Expired'
    return dict(channel_ready=ready,account_verified=verified(doc,config),verified_at=doc.verified_at if verified(doc,config) else None,
        can_authorize=bool(owner and ready and doc.status=='Active' and _company_visible(doc.company)),can_verify=False,verification_status=status if owner else None,
        verification_expires_at=doc.oauth_expires_at if owner else None)


def _company_visible(company):
    from rehab.assessment_api import _visible_link
    return _visible_link('Company',company)


def validate_oauth(doc,old,action):
    if doc.channel!=CHANNEL or doc.status!='Active' or old.status!='Active':deny()
    if action=='oauth_begin':
        if doc.recipient!=frappe.session.user or doc.oauth_status!='Pending' or doc.verified_at or doc.oauth_code_ciphertext or not all(doc.get(k) for k in ('oauth_state_hash','oauth_session_hash','oauth_requested_at','oauth_expires_at','oauth_attempt_id','verification_profile')):deny()
        return
    for key in ('verification_profile','oauth_requested_at','oauth_expires_at','oauth_attempt_id'):
        if str(doc.get(key) or '')!=str(old.get(key) or ''):deny('微信身份验证来源不能改换。')
    valid=False
    if action=='oauth_submit':valid=(doc.recipient==frappe.session.user and old.oauth_status=='Pending' and doc.oauth_status=='Queued' and not doc.oauth_state_hash and bool(doc.oauth_code_ciphertext) and doc.oauth_session_hash==old.oauth_session_hash and not doc.verified_at)
    if action=='oauth_claim':valid=(frappe.session.user=='Administrator' and old.oauth_status=='Queued' and doc.oauth_status=='Exchanging' and not doc.oauth_code_ciphertext and not doc.oauth_state_hash and not doc.verified_at)
    if action=='oauth_result':valid=(frappe.session.user=='Administrator' and old.oauth_status=='Exchanging' and doc.oauth_status in ('Verified','Failed','Unknown') and not doc.oauth_state_hash and not doc.oauth_code_ciphertext and not doc.oauth_session_hash and bool(doc.verified_at)==(doc.oauth_status=='Verified'))
    if action=='oauth_expire':valid=(frappe.session.user=='Administrator' and old.oauth_status in ('Pending','Queued') and doc.oauth_status=='Failed' and get_datetime(old.oauth_expires_at)<=now_datetime() and not doc.oauth_state_hash and not doc.oauth_code_ciphertext and not doc.oauth_session_hash and not doc.verified_at)
    if not valid:deny('微信身份验证状态变更无效。')


def current_binding(name,config):
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():
        doc=frappe.get_doc(BINDING,name)
        return bool(config and doc.channel==CHANNEL and doc.company==config.company and binding_current(doc))


def current_session():
    return checked(session_hash,frappe.conf.encryption_key,frappe.session.user,frappe.session.sid)


@frappe.whitelist(methods=['POST'])
@atomic
@controlled_write
def begin_verification(name,expected_modified,confirmed_authorize=False):
    actor_lock();doc=binding(name,True);version(doc,expected_modified);checked(confirmed,confirmed_authorize)
    config=configuration()
    if doc.recipient!=frappe.session.user or not current_binding(name,config):deny('请由本人在已配置的公众号绑定中发起微信验证。')
    checked(openid,doc.provider_identity);at=now_datetime()
    if doc.oauth_requested_at and (at-get_datetime(doc.oauth_requested_at)).total_seconds()<60:frappe.throw('请至少间隔60秒后再重新发起微信验证。')
    opaque=secrets.token_hex(32)
    doc.update(dict(verification_profile=config.fingerprint,verified_at=None,oauth_state_hash=digest(opaque),oauth_session_hash=current_session(),
        oauth_requested_at=at,oauth_expires_at=at+timedelta(minutes=5),oauth_attempt_id=secrets.token_hex(16),oauth_code_ciphertext=None,oauth_status='Pending'))
    save(doc,'oauth_begin');event(doc,'oauth_begin','接收人本人发起当前登录会话的微信身份核对；没有发送业务通知。')
    return dict(binding=public(doc),authorization_url=authorization_url(config,opaque))


@frappe.whitelist(methods=['POST'])
@atomic
@controlled_write
def submit_authorization(state_value,code):
    actor_lock();opaque=checked(state,state_value)
    if not isinstance(code,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,512}',code):frappe.throw('微信授权票据无效，请重新发起验证。')
    name=frappe.db.get_value(BINDING,{'oauth_state_hash':digest(opaque)},'name')
    if not name:deny('微信身份验证请求无效或已使用，请重新发起。')
    doc=binding(name,True);config=configuration()
    if doc.recipient!=frappe.session.user or not current_binding(name,config) or doc.verification_profile!=config.fingerprint or doc.oauth_status!='Pending' or get_datetime(doc.oauth_expires_at)<=now_datetime() or not hmac.compare_digest(doc.oauth_session_hash or '',current_session()):deny('微信验证须在发起时的本人登录会话中完成，且不能重复使用。')
    from frappe.utils.password import encrypt
    doc.update(dict(oauth_state_hash=None,oauth_code_ciphertext=encrypt(code),oauth_status='Queued'));save(doc,'oauth_submit');event(doc,'oauth_submit','本会话已提交一次性授权票据，等待后台核对；网页不接收微信账号或令牌。')
    return dict(name=doc.name,status='Queued',verified=False,note='已提交微信身份核对，等待后台处理。')


@frappe.whitelist(methods=['POST'])
def get_verification(name):
    doc=binding(name)
    if doc.recipient!=frappe.session.user or doc.channel!=CHANNEL:deny()
    value=public_verification(doc)
    return dict(name=doc.name,status=value['verification_status'],verified=value['account_verified'],verified_at=value['verified_at'],channel_ready=value['channel_ready'])


def process_authorization(name,attempt_id):
    if frappe.session.user!='Administrator':deny()
    try:
        doc=frappe.get_doc(BINDING,name,for_update=True);config=configuration()
        if doc.oauth_status!='Queued' or doc.oauth_attempt_id!=attempt_id:frappe.db.rollback();return
        if not current_binding(name,config) or doc.verification_profile!=config.fingerprint or get_datetime(doc.oauth_expires_at)<=now_datetime():frappe.db.rollback();return
        from frappe.utils.password import decrypt
        code=decrypt(doc.oauth_code_ciphertext)
        doc.update(dict(oauth_status='Exchanging',oauth_code_ciphertext=None));save(doc,'oauth_claim');event(doc,'oauth_claim','即将核对一次微信授权票据；不会重复交换。');frappe.db.commit()
        doc=frappe.get_doc(BINDING,name,for_update=True)
        if doc.status!='Active' or doc.oauth_status!='Exchanging' or doc.oauth_attempt_id!=attempt_id:frappe.db.rollback();return
        if configuration()!=config or not current_binding(name,config) or doc.verification_profile!=config.fingerprint or get_datetime(doc.oauth_expires_at)<=now_datetime():identity,status=None,'Failed'
        else:identity,status=transport.exchange(config,code)
        ok=bool(status=='Verified' and identity and hmac.compare_digest(identity,doc.provider_identity))
        doc.update(dict(oauth_status='Verified' if ok else ('Unknown' if status=='Unknown' else 'Failed'),verified_at=now_datetime() if ok else None,oauth_session_hash=None))
        save(doc,'oauth_result');event(doc,'oauth_result','微信身份核对通过。' if ok else '微信身份核对未通过或结果不明；没有记录原始账号、票据或令牌。');frappe.db.commit()
    except Exception:
        frappe.db.rollback();frappe.log_error(title='公众号身份验证状态待核对',message='验证任务未正常结束；已交换的票据不会自动重用。')


def provider_send(config,payload):
    key='rehab-wechat-service-token:'+config.fingerprint;access=frappe.cache.get_value(key)
    if not isinstance(access,str):
        obtained=transport.token(config)
        if not obtained:return Result('Failed','TOKEN_UNAVAILABLE')
        access,ttl=obtained;frappe.cache.set_value(key,access,expires_in_sec=ttl)
    result=transport.send(access,payload)
    if result.code in ('PROVIDER_40001','PROVIDER_40014','PROVIDER_42001'):frappe.cache.delete_value(key)
    return result


def deliver(name):
    if frappe.session.user!='Administrator':deny()
    from rehab.wecom_delivery import source_current
    doc=frappe.get_doc(DELIVERY,name,for_update=True);config=configuration()
    if doc.status!='Waiting Configuration' or doc.channel!=CHANNEL or not config or doc.company!=config.company:frappe.db.rollback();return 'waiting'
    b=frappe.get_doc(BINDING,doc.binding,for_update=True)
    if not verified(b,config):frappe.db.rollback();return 'waiting'
    if not source_current(doc,config,verified):
        doc.update(dict(status='Suppressed',changed_at=now_datetime(),outcome_code='SOURCE_PERMISSION_OR_PRE_VERIFICATION'));save(doc,'suppress');event(doc,'suppress','来源已变化或预警早于本次微信身份验证；没有发送。');frappe.db.commit();return 'suppressed'
    alert=frappe.get_doc('Rehab Alert',doc.alert)
    payload=message(config,b.provider_identity,doc.delivery_key[:16],alert.detected_at);attempt=secrets.token_hex(16)
    from rehab.wechat_receipt_rules import account_key,recipient_key
    account=account_key(frappe.local.site,doc.company,config.app_id)
    doc.update(dict(status='Sending',attempts=1,attempt_id=attempt,verification_profile=config.fingerprint,changed_at=now_datetime(),
        provider_account_key=account,provider_recipient_digest=recipient_key(account,b.provider_identity),provider_claimed_epoch=str(int(time.time()))));save(doc,'claim');event(doc,'claim','登记唯一公众号发送尝试；后续不自动重发。');frappe.db.commit()
    doc=frappe.get_doc(DELIVERY,name,for_update=True);frappe.get_doc(BINDING,doc.binding,for_update=True);alert=frappe.get_doc('Rehab Alert',doc.alert,for_update=True)
    frappe.get_doc('Rehab Alert Rule',alert.rule,for_update=True);frappe.get_doc(alert.source_doctype,alert.source_name,for_update=True)
    if doc.status!='Sending' or doc.attempt_id!=attempt:frappe.db.rollback();return 'changed'
    result=provider_send(config,payload) if configuration()==config and source_current(doc,config,verified) else Result('Suppressed','AUTHORITY_CHANGED')
    doc.update(dict(status=result.status,outcome_code=result.code,provider_message_id=result.message_id or None,changed_at=now_datetime()));save(doc,'finish');event(doc,'finish',result.code);frappe.db.commit();return result.status


def recover():
    cutoff=now_datetime()-timedelta(minutes=2)
    for row in frappe.db.sql('''select name from `tabRehab Alert Delivery Binding` where channel=%s and status='Active'
        and ((oauth_status in ('Pending','Queued') and oauth_expires_at<=%s) or (oauth_status='Exchanging' and oauth_requested_at<%s))
        order by oauth_expires_at,name limit 20''',(CHANNEL,now_datetime(),cutoff),as_dict=True):
        try:
            d=frappe.get_doc(BINDING,row.name,for_update=True);action=None
            if d.oauth_status in ('Pending','Queued') and get_datetime(d.oauth_expires_at)<=now_datetime():
                d.update(dict(oauth_status='Failed',oauth_state_hash=None,oauth_code_ciphertext=None,oauth_session_hash=None));action='oauth_expire'
            elif d.oauth_status=='Exchanging' and get_datetime(d.oauth_requested_at)<cutoff:
                d.update(dict(oauth_status='Unknown',oauth_session_hash=None));action='oauth_result'
            if action:save(d,action);event(d,action,'身份验证已过期或未正常结束；不重复交换票据。')
            frappe.db.commit()
        except Exception:frappe.db.rollback()
    for row in frappe.get_all(DELIVERY,filters={'channel':CHANNEL,'status':'Sending','changed_at':['<',cutoff]},fields=['name'],limit_page_length=5):
        try:
            d=frappe.get_doc(DELIVERY,row.name,for_update=True)
            if d.status=='Sending' and get_datetime(d.changed_at)<cutoff:
                d.update(dict(status='Unknown',outcome_code='ABANDONED_ATTEMPT',changed_at=now_datetime()));save(d,'finish');event(d,'finish','发送尝试未正常结束，结果不明；没有自动重发。')
            frappe.db.commit()
        except Exception:frappe.db.rollback()


def tick():
    if frappe.session.user!='Administrator':deny()
    conf=get_site_config(cached=False)
    if not available() or conf.get('maintenance_mode') or conf.get('pause_scheduler'):return {'enabled':False,'attempted':0}
    recover();config=configuration()
    if not config:return {'enabled':False,'attempted':0}
    started=time.monotonic();count=0
    for row in frappe.get_all(BINDING,filters={'channel':CHANNEL,'company':config.company,'status':'Active','verification_profile':config.fingerprint,'oauth_status':'Queued','oauth_expires_at':['>',now_datetime()]},fields=['name','oauth_attempt_id'],order_by='oauth_requested_at,name',limit_page_length=5):
        process_authorization(row.name,row.oauth_attempt_id)
        if time.monotonic()-started>12:return {'enabled':True,'attempted':count,'more_possible':True}
    config=configuration()
    if not config:return {'enabled':False,'attempted':count}
    for row in frappe.db.sql('''select d.name from `tabRehab Alert Delivery` d join `tabRehab Alert Delivery Binding` b on b.name=d.binding
        where d.channel=%s and d.status='Waiting Configuration' and d.company=%s and b.status='Active'
        and b.oauth_status='Verified' and b.verified_at is not null and b.verification_profile=%s order by d.created_at,d.name limit 5''',(CHANNEL,config.company,config.fingerprint),as_dict=True):
        try:deliver(row.name);count+=1
        except Exception:frappe.db.rollback();frappe.log_error(title='公众号通知状态待核对',message='发送任务未正常结束；已登记的尝试没有自动重发。')
        if time.monotonic()-started>12:break
    return {'enabled':True,'attempted':count,'more_possible':count==5}


def no_cache(response,request):
    if request.path==CALLBACK:
        response.headers['Cache-Control']='private, no-store';response.headers['Pragma']='no-cache'
        response.headers['Referrer-Policy']='no-referrer';response.headers['X-Frame-Options']='DENY'
        response.headers['Content-Security-Policy']="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
