import frappe
from frappe.model.document import Document
from rehab.admin_policy import _writing

class AdminRecord(Document):
    def validate(self):
        if not _writing.get(): frappe.throw('系统管理记录须通过受控操作保存。', frappe.PermissionError)
    def on_trash(self, *args, **kwargs): frappe.throw('管理记录保留历史，不能删除或重命名。', frappe.PermissionError)
    before_rename = on_trash
    before_cancel = on_trash

class AdminEvidence(AdminRecord):
    def validate(self):
        super().validate()
        if not self.is_new(): frappe.throw('审计证据与操作回执为只读记录。', frappe.PermissionError)

def no_query(user=None): return '1=0'
def no_permission(doc, ptype='read', user=None): return False
