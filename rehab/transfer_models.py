import frappe
from frappe.model.document import Document
from rehab.transfer_rules import REQUEST,action,request_digest,decision_digest

class Preserved(Document):
    def validate(self):
        expected=request_digest(self) if self.doctype==REQUEST else decision_digest(self)
        if not self.is_new() or self.docstatus or self.actor!=frappe.session.user or action()!=expected:
            frappe.throw('转派申请与本人接收/拒绝记录只能通过受控入口追加，不能改写历史。',frappe.PermissionError)
    def on_trash(self,*args,**kwargs):
        frappe.throw('转派责任记录必须保留，不能删除、重命名或作废。',frappe.PermissionError)
    before_cancel=on_trash
    before_rename=on_trash
    before_discard=on_trash

