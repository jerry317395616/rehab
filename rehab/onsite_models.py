"""Private clinical records can only change through the guarded onsite APIs."""
import frappe
from frappe.model.document import Document
from rehab.onsite_rules import action

class TreatmentCheck(Document):
    def validate(self):
        if not self.is_new() or action()!='check' or self.actor!=frappe.session.user or self.docstatus:
            frappe.throw('核验与现场观察记录只能追加，不能直接修改。',frappe.PermissionError)
    def on_trash(self,*args,**kwargs):frappe.throw('核验留痕必须保留。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash

