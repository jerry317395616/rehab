"""Immutable identity leaves and explicitly approved, append-audited merges."""
from contextlib import contextmanager
from contextvars import ContextVar
import frappe
from frappe.model.document import Document

_action=ContextVar('rehab_mpi_operation',default=None)
@contextmanager
def operation(value):
    token=_action.set(value)
    try:yield
    finally:_action.reset(token)

class Retained(Document):
    def on_trash(self,*args,**kwargs):frappe.throw('患者身份映射及审核历史不能删除、改名或作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash

class RehabMPIIdentity(Retained):
    def validate(self):
        action=_action.get();old=self.get_doc_before_save()
        if self.is_new():
            if action!='enroll' or self.status!='Active' or self.merged_into or self.merge_request or self.merged_at:
                frappe.throw('患者主索引只能由受控建档流程创建。',frappe.PermissionError)
        else:
            valid_merge=(action=='merge' and old and old.status=='Active' and not old.merged_into and self.status=='Merged' and self.merged_into and self.merge_request and self.merged_at)
            valid_split=(action=='split' and old and old.status=='Merged' and old.merged_into and self.status=='Active' and not self.merged_into and not self.merge_request and not self.merged_at)
            if not (valid_merge or valid_split) or self.patient!=old.patient:
                frappe.throw('患者主索引只能由独立审核的合并或拆分流程变更。',frappe.PermissionError)

class RehabMPIMergeRequest(Retained):
    def validate(self):
        action=_action.get();old=self.get_doc_before_save()
        if self.is_new():
            if action!='request' or self.action_type not in ('Merge','Split') or self.status!='Pending' or self.requested_by!=frappe.session.user or self.reviewed_by or not self.evidence:
                frappe.throw('合并申请须由实际申请人提交。',frappe.PermissionError)
        else:
            immutable=('action_type','original_parent','source_identity','target_identity','source_patient','target_patient','source_version','target_version','source_patient_version','target_patient_version','source_group_digest','target_group_digest','requested_by','requested_at','evidence','request_key','request_digest')
            if action!='review' or not old or old.status!='Pending' or self.status not in ('Approved','Rejected') or self.reviewed_by!=frappe.session.user or self.reviewed_by==old.requested_by or not self.reviewed_at or not self.review_note:
                frappe.throw('合并申请须由另一位有权限的人员独立复核。',frappe.PermissionError)
            if any(str(self.get(k) or '')!=str(old.get(k) or '') for k in immutable):frappe.throw('不能修改合并申请的身份或证据。',frappe.PermissionError)

class RehabMPIEvent(Retained):
    def validate(self):
        if not self.is_new() or _action.get()!='event' or self.actor!=frappe.session.user or not self.reason:
            frappe.throw('身份合并事件只能由受控流程追加。',frappe.PermissionError)
