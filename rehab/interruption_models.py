import frappe
from frappe.model.document import Document
from rehab.interruption_rules import action

class Preserved(Document):
    def on_trash(self,*args,**kwargs):
        frappe.throw('中断交接、医师复核及后续处理必须保留，不支持删除、改名或作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
    def validate(self):
        if not self.is_new() or self.docstatus or self.actor!=frappe.session.user or action()!=self.doctype:
            frappe.throw('中断交接及复核只能通过受控入口由本人追加保存。',frappe.PermissionError)
