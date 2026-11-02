import frappe
from frappe.model.document import Document
from rehab.patient_archive_audit import recording


class RehabPatientArchiveAccess(Document):
    def before_insert(self):
        if not recording() or self.actor!=frappe.session.user:
            frappe.throw('档案访问记录只能由受控查看流程追加。',frappe.PermissionError)

    def validate(self):
        if not self.is_new() or not recording() or self.actor!=frappe.session.user:
            frappe.throw('档案访问记录不能直接修改。',frappe.PermissionError)

    def on_trash(self,*args,**kwargs):
        frappe.throw('档案访问记录不能删除或改名。',frappe.PermissionError)

    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
