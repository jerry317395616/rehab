"""Retained episode identities and independently audited source associations."""
import json
import frappe
from frappe.model.document import Document
from rehab.patient_episode_rules import EPISODE,LINK,EVENT,operation,context,source_digest,active_key,SOURCES


def same(doc,old,mutable):
    for field in doc.meta.fields:
        key=field.fieldname
        if key not in mutable and str(doc.get(key) or '')!=str(old.get(key) or ''):
            frappe.throw('康复诊疗过程及来源的原始身份不能改写。',frappe.PermissionError)


class PatientEpisodeDocument(Document):
    def guard(self):
        allowed={EPISODE:('episode_create','episode_close'),LINK:('link_create','link_review','link_withdraw'),EVENT:('event',)}
        if self.docstatus or operation() not in allowed.get(self.doctype,()):
            frappe.throw('康复诊疗过程及关联只能通过患者档案受控操作。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard

    def validate(self):
        self.guard();old=self.get_doc_before_save();action=operation()
        if self.doctype==EVENT:
            if old or self.actor!=frappe.session.user or not self.event_time or not self.action:
                frappe.throw('康复诊疗过程事件无效。',frappe.PermissionError)
            return
        if self.doctype==EPISODE:
            context(self.encounter_key)
            if not old:
                if action!='episode_create' or self.status!='Active' or self.opened_by!=frappe.session.user or not self.opened_at or self.closed_by or self.closed_at:
                    frappe.throw('康复诊疗过程初始状态无效。',frappe.PermissionError)
            else:
                same(self,old,{'status','closed_by','closed_at','close_reason'})
                if action!='episode_close' or old.status!='Active' or self.status!='Closed' or self.closed_by!=frappe.session.user or not self.closed_at or not self.close_reason:
                    frappe.throw('结束康复诊疗过程须记录本人、时间及原因。',frappe.PermissionError)
            return
        try:identity=json.loads(self.source_json)
        except (ValueError,TypeError):frappe.throw('关联来源身份无效。')
        expected={'section','doctype','name','patient','company','encounter_key','context_verified'}
        if not isinstance(identity,dict) or set(identity)!=expected or identity.get('doctype')!=SOURCES.get(identity.get('section')):
            frappe.throw('关联来源身份无效。')
        canonical=json.dumps(identity,ensure_ascii=False,sort_keys=True,separators=(',',':'))
        if canonical!=self.source_json or source_digest(identity)!=self.source_digest or any(identity.get(k)!=self.get(k) for k in ('patient','company')):
            frappe.throw('关联来源身份或摘要不一致。')
        if self.section!=identity['section'] or self.source_name!=identity['name']:
            frappe.throw('关联来源编号不一致。')
        if not old:
            if action!='link_create' or self.created_by!=frappe.session.user or not self.created_at or self.status not in ('Pending','Active'):
                frappe.throw('来源关联初始状态无效。',frappe.PermissionError)
            if self.match_basis=='Matched' and (self.status!='Active' or self.reviewed_by!=frappe.session.user or not self.reviewed_at):
                frappe.throw('明确关联须由操作人员确认。')
            if self.match_basis=='NeedsReview' and (self.status!='Pending' or self.reviewed_by or self.reviewed_at or not self.evidence):
                frappe.throw('历史未关联来源须先登记核对依据。')
            if self.match_basis not in ('Matched','NeedsReview'):frappe.throw('来源核对类型无效。')
        elif action=='link_review':
            same(self,old,{'status','reviewed_by','reviewed_at','review_note','active_key'})
            if old.status!='Pending' or self.status not in ('Active','Rejected') or self.reviewed_by!=frappe.session.user or self.reviewed_by==self.created_by or not self.reviewed_at or not self.review_note:
                frappe.throw('历史来源须由另一位临床人员独立核对。')
        elif action=='link_withdraw':
            same(self,old,{'status','withdrawn_by','withdrawn_at','withdraw_note','active_key'})
            if old.status not in ('Pending','Active') or self.status!='Withdrawn' or self.withdrawn_by!=frappe.session.user or not self.withdrawn_at or not self.withdraw_note:
                frappe.throw('撤销关联须记录本人、时间及原因。')
        else:frappe.throw('关联操作无效。')
        expected_key=active_key(identity) if self.status=='Active' else None
        if (self.active_key or None)!=expected_key:frappe.throw('来源唯一关联键不一致。')

    def on_trash(self,*args,**kwargs):
        frappe.throw('康复诊疗过程及关联历史不可删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_discard=on_trash
    before_cancel=on_trash
