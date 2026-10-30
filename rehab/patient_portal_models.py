import json
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.screening_rules import operation
from rehab.patient_portal_rules import ACCESS,EVENT,MESSAGE,CHANGE,POLICY,canonical,digest,contact_change,contact_feedback

class PatientPortalDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='patient-portal':frappe.throw('请通过患者服务入口操作，授权与沟通资料不可直接改写。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==ACCESS:
            c=json.loads(self.consent_json)
            if digest(c)!=self.consent_digest or canonical(c)!=self.consent_json:frappe.throw('患者同意文本摘要不一致。')
            if not old:
                if self.status!='Pending Consent' or self.granted_by!=frappe.session.user or c!=POLICY or self.consented_at or self.revoked_at:frappe.throw('须从身份核对后的待本人同意授权建立。')
            else:
                same(self,old,{'status','consented_at','revoked_by','revoked_at','revoke_reason','active_key'})
                allowed={'Pending Consent':{'Active','Revoked'},'Active':{'Revoked'}}
                if self.status not in allowed.get(old.status,set()):frappe.throw('授权状态变更无效。')
                if old.consented_at and str(self.consented_at)!=str(old.consented_at):frappe.throw('原患者同意时间不能改写。')
            if self.status=='Active' and not self.consented_at:frappe.throw('须由本人明确同意。')
            if self.status=='Revoked' and not all((self.revoked_at,self.revoked_by,self.revoke_reason)):frappe.throw('撤回须留痕。')
            expected=digest([self.portal_user,self.company]) if self.status!='Revoked' else None
            if (self.active_key or None)!=expected:frappe.throw('患者授权有效键不一致。')
            return
        parent=frappe.get_doc(ACCESS,self.access)
        if self.patient!=parent.patient or self.company!=parent.company:frappe.throw('患者服务记录与授权的患者机构不一致。')
        if self.doctype in (EVENT,MESSAGE):
            if old:frappe.throw('授权事件与实际留言仅可追加。',frappe.PermissionError)
            if self.doctype==MESSAGE and (digest(self.body)!=self.body_digest or self.sender!=frappe.session.user):frappe.throw('留言内容或发送人不一致。')
            return
        c=contact_change(self.content_json)
        if canonical(c)!=self.content_json or digest(c)!=self.content_digest:frappe.throw('联系方式申请摘要不一致。')
        if old:
            same(self,old,{'status','reviewed_by','reviewed_at','review_note','patient_feedback'})
            if self.status in ('Applied','Rejected') and contact_feedback('apply' if self.status=='Applied' else 'reject',self.patient_feedback or '')!=(self.patient_feedback or ''):frappe.throw('患者处理说明无效。')
            if self.status=='Cancelled' and self.patient_feedback:frappe.throw('患者撤销不能填写医院处理说明。')
            if old.status!='Submitted' or self.status not in ('Applied','Rejected','Cancelled') or not all((self.reviewed_by,self.reviewed_at,self.review_note)):frappe.throw('仅未处理申请可留痕处理。')
        elif self.patient_feedback or self.status!='Submitted' or self.requested_by!=frappe.session.user:frappe.throw('联系方式变更须由本人提出。')
    def on_trash(self,*args,**kw):frappe.throw('患者授权、实际留言、申请及事件须保留，不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
