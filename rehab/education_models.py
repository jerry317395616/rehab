import json
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.education_rules import ASSIGNMENT,CONSENT,EVENT,POLICY,operation,canonical,digest,note

class EducationDocument(Document):
    def guard(self):
        if self.docstatus or not operation():frappe.throw('请通过患者宣教工作台或患者本人入口办理。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();action=operation();old=self.get_doc_before_save()
        if self.doctype==CONSENT:
            if self.policy_json!=canonical(POLICY) or self.policy_digest!=digest(POLICY):frappe.throw('宣教服务确认文本不一致。')
            grant=frappe.get_doc('Rehab Patient Access',self.access)
            if (self.patient,self.company,self.portal_user)!=(grant.patient,grant.company,grant.portal_user):frappe.throw('宣教确认的本人关联不一致。')
            if not old:
                if action!='enroll' or self.status!='Active' or self.portal_user!=frappe.session.user or not self.confirmed_at:frappe.throw('须由当前患者本人明确开启宣教服务。')
            else:
                same(self,old,{'status','active_key','revoked_at','revoke_reason'})
                if action!='unenroll' or old.status!='Active' or self.status!='Revoked' or self.portal_user!=frappe.session.user or not self.revoked_at or not self.revoke_reason:frappe.throw('仅本人可关闭宣教服务。')
            expected=digest([self.access,POLICY['version']]) if self.status=='Active' else None
            if (self.active_key or None)!=expected:frappe.throw('宣教服务确认状态不一致。')
        elif self.doctype==ASSIGNMENT:
            grant=frappe.get_doc('Rehab Patient Access',self.access)
            if (self.patient,self.company,self.portal_user)!=(grant.patient,grant.company,grant.portal_user):frappe.throw('宣教患者及机构关联不一致。')
            content=json.loads(self.content_json)
            if canonical(content)!=self.content_json or digest(content)!=self.content_digest or content.get('audience')!='Education':frappe.throw('宣教内容归档摘要不一致。')
            if self.title!=content['title'] or self.category!=content['category'] or self.staff_note!=note(self.staff_note):frappe.throw('宣教索引或发送说明不一致。')
            if not old:
                if action!='create' or self.status!='Draft' or self.created_by!=frappe.session.user or self.sent_at or self.opened_at or self.acknowledged_at:frappe.throw('须先建立未发送的宣教草稿。')
            else:
                allowed={'edit':{'article','content_json','content_digest','title','category','staff_note','active_key'},
                    'send':{'status','sent_by','sent_at','consent','consent_digest'},'withdraw':{'status','active_key','closed_by','closed_at','close_reason'},
                    'delete':{'status','active_key','closed_by','closed_at','close_reason'},'open':{'opened_at'},'acknowledge':{'acknowledged_at'}}
                if action not in allowed:frappe.throw('宣教业务操作无效。')
                same(self,old,allowed[action])
                if action in ('edit','send','delete') and old.status!='Draft':frappe.throw('只能修改、发送或删除未发送草稿。')
                target={'send':'Available','delete':'Deleted','withdraw':'Withdrawn'}
                if action in target and self.status!=target[action]:frappe.throw('宣教状态与办理操作不一致。')
                if action in ('withdraw','open','acknowledge') and old.status!='Available':frappe.throw('当前宣教记录状态已变化。')
                if action in ('open','acknowledge') and self.portal_user!=frappe.session.user:frappe.throw('回执仅可由当前患者本人提交。')
                if action=='open' and (old.opened_at or not self.opened_at) or action=='acknowledge' and (old.acknowledged_at or not self.acknowledged_at):frappe.throw('首次查阅和确认时间不能改写。')
            if self.status=='Available' and not all((self.sent_at,self.sent_by,self.consent,self.consent_digest)):frappe.throw('宣教发送须有有效的本人服务确认及真实发送记录。')
            if action=='send':
                enrollment=frappe.get_doc(CONSENT,self.consent)
                if self.sent_by!=frappe.session.user or grant.status!='Active' or enrollment.status!='Active' or (enrollment.access,enrollment.patient,enrollment.company,enrollment.portal_user)!=(self.access,self.patient,self.company,self.portal_user) or enrollment.policy_digest!=self.consent_digest:frappe.throw('发送时的本人服务确认或实际发送人不一致。')
            if self.status in ('Withdrawn','Deleted') and not all((self.closed_by,self.closed_at,self.close_reason)):frappe.throw('撤回或删除须留痕。')
            if self.acknowledged_at and not self.opened_at:frappe.throw('须先打开资料，再确认收到。')
            expected=digest([self.access,self.article]) if self.status in ('Draft','Available') else None
            if (self.active_key or None)!=expected:frappe.throw('患者宣教当前记录唯一键不一致。')
        elif self.doctype==EVENT:
            if old or action!='event' or self.actor!=frappe.session.user or bool(self.assignment)==bool(self.consent):frappe.throw('宣教历史仅可追加。',frappe.PermissionError)
            parent=frappe.get_doc(ASSIGNMENT if self.assignment else CONSENT,self.assignment or self.consent)
            if (self.patient,self.company)!=(parent.patient,parent.company):frappe.throw('宣教历史来源不一致。')
    def on_trash(self,*args,**kwargs):frappe.throw('宣教资料、本人确认及回执须保留，请使用关闭、撤回或删除草稿。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
