"""Append-only clinical referral snapshots, accessible through the controlled API."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.referral_rules import application, feedback

_action = ContextVar('rehab_referral_operation', default=None)

@contextmanager
def operation(action):
    token = _action.set(action)
    try:
        yield
    finally:
        _action.reset(token)

class Retained(Document):
    def on_trash(self, *args, **kwargs):
        frappe.throw('转介及其历史记录须保留。', frappe.PermissionError)
    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash

class RehabReferral(Retained):
    def validate(self):
        action = _action.get(); old = self.get_doc_before_save()
        if self.docstatus:
            frappe.throw('转介须通过工作台处理。', frappe.PermissionError)
        if not old:
            if action != 'submit' or self.status != 'Submitted' or self.requester != frappe.session.user or self.feedback_json:
                frappe.throw('转介须由申请人提交。', frappe.PermissionError)
        else:
            mutations = {
                'return': ({'Submitted'}, 'Returned', {'status'}),
                'resubmit': ({'Returned'}, 'Submitted', {'status','application_json','application_digest'}),
                'accept': ({'Submitted'}, 'Accepted', {'status'}),
                'transfer': ({'Submitted','Accepted'}, 'Submitted', {'status','recipient','target_department'}),
                'feedback': ({'Accepted'}, 'Feedback', {'status','feedback_json','feedback_digest'}),
                'correct_feedback': ({'Feedback'}, 'Feedback', {'feedback_json','feedback_digest'}),
            }
            if action not in mutations:
                frappe.throw('转介须通过工作台处理。', frappe.PermissionError)
            allowed, target, mutable = mutations[action]
            if old.status not in allowed or self.status != target:
                frappe.throw('当前转介状态不允许此操作。')
            same(self, old, mutable)
        try:
            value = json.loads(self.application_json)
            if application(value) != value or digest(value) != self.application_digest:
                raise ValueError('申请摘要不一致。')
            if self.feedback_json:
                value = json.loads(self.feedback_json)
                if feedback(value) != value or digest(value) != self.feedback_digest:
                    raise ValueError('反馈摘要不一致。')
            elif self.feedback_digest:
                raise ValueError('反馈内容缺失。')
        except (ValueError, TypeError, KeyError) as error:
            frappe.throw(str(error))

class RehabReferralEvent(Retained):
    def validate(self):
        if self.docstatus or not self.is_new() or _action.get() != 'event' or self.actor != frappe.session.user:
            frappe.throw('转介事件只能由实际操作人追加。', frappe.PermissionError)
        try:
            if digest(json.loads(self.snapshot_json)) != self.snapshot_digest:
                raise ValueError('转介快照摘要不一致。')
        except (ValueError, TypeError):
            frappe.throw('转介快照摘要不一致。')
