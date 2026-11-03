"""Record requests only. A request never grants patient access."""
from contextvars import ContextVar
import frappe
from frappe.model.document import Document

creating=ContextVar('rehab_access_request_create',default=False)

class RehabAccessRequest(Document):
    def validate(self):
        if not self.is_new() or not creating.get() or self.requested_by!=frappe.session.user or self.status!='Pending':
            frappe.throw('调阅申请须通过患者列表登记，申请本身不会授予访问权限。',frappe.PermissionError)
    def on_trash(self,*args,**kwargs):frappe.throw('调阅申请保留审计记录，不能删除或更名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
