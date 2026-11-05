"""Retained hold and release evidence; only the controlled API may write it."""
import frappe
from frappe.model.document import Document
from rehab.patient_episode_rules import context
from rehab.treatment_hold_rules import operation


class TreatmentHoldDocument(Document):
    def guard(self):
        if self.docstatus or operation() not in ('create', 'resume', 'stop'):
            frappe.throw('治疗暂停记录只能通过受控操作维护。', frappe.PermissionError)

    before_insert = guard
    before_validate = guard

    def validate(self):
        self.guard()
        context(self.encounter_key)
        old = self.get_doc_before_save()
        if not old:
            if (operation() not in ('create', 'stop') or self.status != ('Stopped' if operation() == 'stop' else 'Active') or
                self.paused_by != frappe.session.user or not self.paused_at or not self.reason or
                self.resumed_by or self.resumed_at or self.resume_note):
                frappe.throw('暂停记录初始状态无效。', frappe.PermissionError)
            if self.treatment_task and not self.rehab_order:
                frappe.throw('单次暂停必须关联任务对应的医嘱。')
            if operation() == 'stop' and (not self.rehab_order or self.treatment_task or self.therapist):
                frappe.throw('结束治疗必须明确一张医嘱，不能限制为单人或单次任务。')
            if self.get('scope_starts_at') or self.get('scope_ends_at'):
                from frappe.utils import get_datetime
                scheduled_stop=operation()=='stop' and self.get('scope_starts_at') and not self.get('scope_ends_at')
                if not scheduled_stop and (not self.get('scope_starts_at') or not self.get('scope_ends_at') or get_datetime(self.scope_ends_at)<=get_datetime(self.scope_starts_at)):
                    frappe.throw('暂停时段须完整且结束晚于开始。')
        else:
            for field in self.meta.fields:
                key = field.fieldname
                if key not in ('status', 'resumed_by', 'resumed_at', 'resume_note') and str(self.get(key) or '') != str(old.get(key) or ''):
                    frappe.throw('暂停范围与原始依据不能改写。', frappe.PermissionError)
            if (operation() != 'resume' or old.status != 'Active' or self.status != 'Resumed' or
                self.resumed_by != frappe.session.user or not self.resumed_at or not self.resume_note):
                frappe.throw('恢复治疗必须记录操作人、时间和依据。', frappe.PermissionError)

    def on_trash(self, *args, **kwargs):
        frappe.throw('暂停及恢复记录必须保留，不能删除或重命名。', frappe.PermissionError)

    before_rename = on_trash
    before_discard = on_trash
    before_cancel = on_trash
