import frappe
from frappe.model.document import Document
from rehab.schedule_change_rules import permitted,seal

class Preserved(Document):
 def validate(self):
  if not self.is_new() or self.docstatus or self.actor!=frappe.session.user or not permitted(self) or self.content_digest!=seal(self):
   frappe.throw('预约版本、改约取消及通知记录仅可通过受控入口追加，不能改写。',frappe.PermissionError)
 def on_trash(self,*a,**kw):frappe.throw('预约与处理历史必须保留，不能删除、改名或作废。',frappe.PermissionError)
 before_cancel=on_trash
 before_discard=on_trash
 before_rename=on_trash
