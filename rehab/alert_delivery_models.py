"""Retained external notification bindings; no generic document writes."""
import json
import frappe
from frappe.model.document import Document
from rehab.alert_delivery_rules import POLICY,channel,external_id,identity_key,operation
from rehab.alert_rules import canonical
from rehab.assessment_rules import digest
from rehab.followup_models import same

BINDING='Rehab Alert Delivery Binding'
DELIVERY='Rehab Alert Delivery'
EVENT='Rehab Alert Delivery Event'

class DeliveryDocument(Document):
    def guard(self):
        allowed={BINDING:('register','consent','revoke','challenge','challenge_send','challenge_result','challenge_verify','oauth_begin','oauth_submit','oauth_claim','oauth_result','oauth_expire'),DELIVERY:('queue','suppress','claim','finish'),EVENT:('event',)}
        if self.docstatus or operation() not in allowed.get(self.doctype,()):
            frappe.throw('外部通知资料须通过受控操作维护。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard

    def validate(self):
        self.guard();old=self.get_doc_before_save();action=operation()
        if self.doctype==BINDING:
            try:channel(self.channel);external_id(self.provider_identity)
            except ValueError as error:frappe.throw(str(error))
            if self.identity_digest!=digest([self.channel,self.provider_identity]):frappe.throw('渠道账号摘要不一致。')
            consent=json.loads(self.consent_json)
            if self.consent_json!=canonical(consent) or self.consent_digest!=digest(consent):frappe.throw('通知同意说明摘要不一致。')
            expected=digest([self.company,self.recipient,self.channel]) if self.status!='Revoked' else None
            if (self.binding_key or None)!=expected:frappe.throw('通知绑定有效键不一致。')
            expected_external=digest(identity_key(self.company,self.channel,self.provider_identity)) if self.status!='Revoked' else None
            if (self.external_active_key or None)!=expected_external:frappe.throw('渠道账号唯一键不一致。')
            if not old:
                if action!='register' or self.status!='Pending Consent' or self.registered_by!=frappe.session.user or self.consented_at or consent!=POLICY:frappe.throw('须先完成账号核对并等待本人同意。')
            else:
                from rehab.wecom_delivery import VERIFICATION_FIELDS,validate_verification
                from rehab.wechat_service_api import OAUTH_FIELDS,validate_oauth
                mutable={'status','binding_key','external_active_key','consented_at','revoked_by','revoked_at','revoke_reason'}
                if action in ('challenge','challenge_send','challenge_result','challenge_verify','revoke'):mutable.update(VERIFICATION_FIELDS)
                if action.startswith('oauth_') or action=='revoke':mutable.update(OAUTH_FIELDS)
                same(self,old,mutable)
                if action.startswith('challenge'):validate_verification(self,old,action)
                if action.startswith('oauth_'):validate_oauth(self,old,action)
                if action=='consent' and (old.status!='Pending Consent' or self.status!='Active' or self.recipient!=frappe.session.user or not self.consented_at):frappe.throw('须由接收人本人明确同意。',frappe.PermissionError)
                if action=='revoke' and (old.status not in ('Pending Consent','Active') or self.status!='Revoked' or not all((self.revoked_by,self.revoked_at,self.revoke_reason)) or self.revoked_by!=frappe.session.user):frappe.throw('撤回状态无效。')
                if old.consented_at and str(old.consented_at)!=str(self.consented_at):frappe.throw('原同意时间不可改写。')
            return
        if self.doctype==DELIVERY:
            binding=frappe.get_doc(BINDING,self.binding);alert=frappe.get_doc('Rehab Alert',self.alert)
            if (self.company,self.recipient,self.channel)!=(binding.company,binding.recipient,binding.channel) or (self.company,self.recipient)!=(alert.company,alert.recipient):frappe.throw('通知接收关系不一致。')
            if self.delivery_key!=digest([self.binding,self.alert]):frappe.throw('通知唯一键不一致。')
            if not old:
                if action!='queue' or self.status!='Waiting Configuration' or self.attempts or self.outcome_code:frappe.throw('未接通渠道不能标记发送。')
            else:
                snapshots={'provider_account_key','provider_recipient_digest','provider_claimed_epoch'}
                same(self,old,{'status','changed_at','outcome_code','attempts','attempt_id','verification_profile','provider_message_id'}|snapshots)
                valid=(action=='suppress' and old.status=='Waiting Configuration' and self.status=='Suppressed' and self.attempts==old.attempts)
                if action=='claim':valid=(frappe.session.user=='Administrator' and old.status=='Waiting Configuration' and self.status=='Sending' and not old.attempts and self.attempts==1 and bool(self.attempt_id) and bool(self.verification_profile))
                if action=='claim' and self.channel=='WeChat Service Account':
                    from rehab.wechat_service_api import configuration
                    from rehab.wechat_receipt_rules import account_key,recipient_key,epoch
                    config=configuration()
                    if not config or config.fingerprint!=self.verification_profile:frappe.throw('公众号配置已变化，未发送。')
                    account=account_key(frappe.local.site,self.company,config.app_id)
                    if self.provider_account_key!=account or self.provider_recipient_digest!=recipient_key(account,binding.provider_identity):frappe.throw('公众号发送身份快照不一致。')
                    try:epoch(self.provider_claimed_epoch)
                    except ValueError:frappe.throw('发送尝试时间无效。')
                elif any(str(self.get(k) or '')!=str(old.get(k) or '') for k in snapshots):frappe.throw('发送身份快照不能改写。')
                if action=='finish':valid=(frappe.session.user=='Administrator' and old.status=='Sending' and self.status in ('Accepted','Failed','Unknown','Suppressed') and self.attempts==old.attempts and self.attempt_id==old.attempt_id and self.verification_profile==old.verification_profile)
                if not valid:frappe.throw('通知状态变更无效。')
            return
        if old or self.actor!=frappe.session.user:frappe.throw('通知事件只能追加。',frappe.PermissionError)

    def on_trash(self,*args,**kwargs):frappe.throw('通知绑定和事件必须保留，不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
