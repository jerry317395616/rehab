import frappe
from frappe.model.document import Document
from rehab.insurance_repricing import validate_request

class RehabInsuranceRepricing(Document):
    before_validate=validate_request
    before_insert=validate_request
    validate=validate_request
    def on_trash(self,*a,**kw):frappe.throw('核价原申请和独立审核记录必须保留，不能删除、重命名或作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
