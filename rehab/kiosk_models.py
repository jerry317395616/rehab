"""Immutable source-bound terminal registrations and explicit patient consent."""
import json
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.kiosk_rules import STATION,PASS,EVENT,OPERATION,POLICY,canonical,digest,token,token_hash

def binding(d):return [frappe.local.site,d.station,d.station_digest,d.access,d.treatment_task,d.created_by,str(d.issued_at),str(d.expires_at),d.source_digest,d.policy_digest]

def pass_value(d):return token(frappe.local.conf.get('encryption_key'),d.nonce,binding(d))

def validate_pass(d,check_token=True):
 source=json.loads(d.source_json);station=json.loads(d.station_json)
 if canonical(source)!=d.source_json or digest(source)!=d.source_digest or canonical(station)!=d.station_json or digest(station)!=d.station_digest:frappe.throw('到诊码来源摘要不一致。')
 if (d.patient,d.company,d.treatment_task)!=(source['task']['patient'],source['task']['company'],source['task']['name']) or station['name']!=d.station or station['company']!=d.company:frappe.throw('到诊码与原始患者、机构、终端或安排不一致。')
 grant=frappe.get_doc('Rehab Patient Access',d.access)
 if (grant.patient,grant.company,grant.portal_user)!=(d.patient,d.company,d.created_by):frappe.throw('到诊码与本人授权不一致。')
 if d.policy_json!=canonical(POLICY) or d.policy_digest!=digest(POLICY):frappe.throw('到诊码本人同意版本不一致。')
 if check_token and token_hash(pass_value(d))!=d.token_hash:frappe.throw('到诊码安全凭据已变化。')
 return source,station

def validate_checkin(d,old):
 from rehab.patient_service_rules import CHECKIN
 if d.doctype!=CHECKIN or not d.get('kiosk_pass') or d.visit_code:frappe.throw('终端签到来源互斥关系无效。')
 p=frappe.get_doc(PASS,d.kiosk_pass);validate_pass(p,False)
 if str(d.patient_consented_at)!=str(p.issued_at):frappe.throw('本人手机明确同意时间与原始到诊码不一致。')
 if (d.access,d.patient,d.company,d.treatment_task,d.confirmed_by,d.kiosk_station,d.processed_by,d.source_json,d.source_digest,d.policy_json,d.policy_digest)!=(p.access,p.patient,p.company,p.treatment_task,p.created_by,p.station,json.loads(p.station_json)['kiosk_user'],p.source_json,p.source_digest,p.policy_json,p.policy_digest):frappe.throw('终端签到与本人明确同意的原始到诊码不一致。')
 if old:
  same(d,old,{'status','service_key','voided_by','voided_at','void_reason'})
  if old.status!='Confirmed' or d.status!='Voided' or not all((d.voided_by,d.voided_at,d.void_reason)):frappe.throw('签到仅可留痕作废。')
 elif OPERATION.get()!='confirm' or p.status!='Issued' or d.status!='Confirmed' or frappe.session.user!=d.processed_by:frappe.throw('终端签到须由本人已同意的当前专用终端办理。')
 expected=digest([d.patient,d.company,d.treatment_task]) if d.status=='Confirmed' else None
 if (d.service_key or None)!=expected:frappe.throw('有效签到唯一键不一致。')

class KioskDocument(Document):
 def guard(self):
  allowed={STATION:{'register','revoke'},PASS:{'issue','cancel','redeem'},EVENT:{'event'}}
  if self.docstatus or OPERATION.get() not in allowed.get(self.doctype,set()):frappe.throw('请使用签到终端受控入口，不能直接修改原始记录。',frappe.PermissionError)
 before_insert=guard
 before_validate=guard
 def validate(self):
  self.guard();old=self.get_doc_before_save()
  if self.doctype==EVENT:
   if old or self.actor!=frappe.session.user or self.reference_doctype not in (STATION,PASS,'Rehab Visit Checkin'):frappe.throw('签到终端事件仅可按实际操作者追加。')
   parent=frappe.get_doc(self.reference_doctype,self.reference_name)
   if self.company!=parent.company:frappe.throw('终端事件与原始机构不一致。')
   return
  if self.doctype==STATION:
   content=json.loads(self.content_json)
   if canonical(content)!=self.content_json or digest(content)!=self.content_digest or any(str(self.get(k))!=str(v) for k,v in content.items()):frappe.throw('终端配置摘要不一致。')
   if old:
    same(self,old,{'status','active_key','revoked_by','revoked_at','revoke_reason'})
    if old.status!='Active' or self.status!='Revoked' or not all((self.revoked_by,self.revoked_at,self.revoke_reason)):frappe.throw('终端原配置只能留痕停用，调整须重新登记。')
   elif self.status!='Active' or self.created_by!=frappe.session.user:frappe.throw('终端须由当前管理人员明确登记启用。')
   expected=digest(self.kiosk_user) if self.status=='Active' else None
  else:
   validate_pass(self,not old or self.status=='Redeemed')
   if old:
    same(self,old,{'status','active_key','redeemed_by','redeemed_at','checkin'})
    if old.status!='Issued' or self.status not in ('Redeemed','Cancelled','Expired'):frappe.throw('到诊码只可使用一次或终止。')
    if self.status=='Redeemed':
     d=frappe.get_doc('Rehab Visit Checkin',self.checkin)
     if not all((self.redeemed_at,self.redeemed_by)) or d.kiosk_pass!=self.name or d.processed_by!=self.redeemed_by or self.redeemed_by!=frappe.session.user:frappe.throw('到诊码使用须保留真实终端与签到记录。')
   elif self.status!='Issued' or self.created_by!=frappe.session.user:frappe.throw('到诊码须由患者本人明确同意后生成。')
   expected=digest([self.patient,self.company,self.treatment_task]) if self.status=='Issued' else None
  if (self.active_key or None)!=expected:frappe.throw('终端或到诊码有效索引不一致。')
 def on_trash(self,*args,**kwargs):frappe.throw('终端配置、到诊码和事件须保留，不能删除、取消或重命名。',frappe.PermissionError)
 before_rename=on_trash
 before_cancel=on_trash
 before_discard=on_trash
