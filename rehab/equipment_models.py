"""Retained equipment records. The controlled API supplies authorization."""
import frappe
from frappe.model.document import Document
from rehab.equipment_rules import operation, record_digest


class EquipmentDocument(Document):
    def validate(self):
        allowed = {
            "Rehab Equipment Plan": ("plan_create", "plan_retire"),
            "Rehab Equipment Inspection": ("inspection",),
            "Rehab Equipment Hold": ("hold_create", "hold_release", "hold_cancel", "inspection"),
            "Rehab Equipment Event": ("event",),
        }
        if operation.get() not in allowed.get(self.doctype, ()):
            frappe.throw("设备巡检与停用记录须从设备管理工作台操作。", frappe.PermissionError)
        old = self.get_doc_before_save()
        if self.doctype in ("Rehab Equipment Inspection", "Rehab Equipment Event") and old:
            frappe.throw("归档设备记录不可改写。", frappe.PermissionError)
        if old:
            mutable = {"Rehab Equipment Plan": {"status", "retired_by", "retired_at", "retirement_reason"},
                       "Rehab Equipment Hold": {"status", "released_at", "released_by", "resolution", "resolution_reference"}}[self.doctype]
            for field in self.meta.fields:
                if field.fieldname not in mutable and old.get(field.fieldname) != self.get(field.fieldname):
                    frappe.throw("已有设备记录的原始内容不能改写。", frappe.PermissionError)
        if self.doctype == "Rehab Equipment Inspection" and self.content_digest != record_digest(self):
            frappe.throw("巡检记录摘要校验失败。")

    def on_trash(self, *args, **kwargs):
        frappe.throw("设备记录须保留追溯，不能删除、作废或重命名。", frappe.PermissionError)

    before_rename = on_trash
    before_discard = on_trash
    before_cancel = on_trash
