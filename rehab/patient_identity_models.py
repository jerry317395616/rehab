"""Immutable recovery request; all transitions go through the controlled API."""
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.patient_portal_rules import digest
from rehab.patient_identity_rules import OUTCOME, decision
from rehab.screening_rules import operation


def request_digest(doc):
    return digest([doc.patient, doc.company, doc.old_user or '', doc.new_user,
                   str(doc.patient_modified), doc.identity_reference, doc.requested_by])


class PatientIdentityRecovery(Document):
    def guard(self):
        if self.docstatus or operation() != 'patient-identity-recovery':
            frappe.throw('请通过患者身份核对入口处理恢复申请。', frappe.PermissionError)

    before_insert = guard
    before_validate = guard

    def validate(self):
        self.guard()
        old = self.get_doc_before_save()
        if self.request_digest != request_digest(self):
            frappe.throw('身份恢复申请摘要不一致。')
        if old:
            same(self, old, {'status', 'reviewed_by', 'reviewed_at', 'review_note', 'active_key'})
            if not all((self.reviewed_by, self.reviewed_at, self.review_note)):
                frappe.throw('处理须登记实际人员、时间和依据。')
            action=next((key for key,value in OUTCOME.items() if value==self.status),None)
            try:decision(old.status,self.requested_by,self.reviewed_by,action)
            except ValueError as error:frappe.throw(str(error))
        elif self.status != 'Submitted' or self.requested_by != frappe.session.user or self.reviewed_by:
            frappe.throw('身份恢复须从待复核申请建立。')
        expected = digest([self.patient]) if self.status == 'Submitted' else None
        if (self.active_key or None) != expected:
            frappe.throw('身份恢复待处理键不一致。')

    def on_trash(self, *args, **kwargs):
        frappe.throw('身份恢复申请须保留，不能删除或重命名。', frappe.PermissionError)

    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash
