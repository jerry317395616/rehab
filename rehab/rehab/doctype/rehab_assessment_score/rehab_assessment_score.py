import frappe
from frappe.model.document import Document


class RehabAssessmentScore(Document):
    def before_insert(self):
        self._deny()

    def before_validate(self):
        self._deny()

    def before_update_after_submit(self):
        self._deny()

    def on_trash(self):
        self._deny()

    def before_rename(self, old, new, merge=False):
        self._deny()

    def rename(self, *args, **kwargs):
        self._deny()

    def _deny(self):
        # Parent Document writes child rows atomically via db_insert/db_update; all
        # independent child document mutations must be rejected.
        frappe.throw("评估评分不能独立修改，请使用所属评估任务。", frappe.PermissionError)
