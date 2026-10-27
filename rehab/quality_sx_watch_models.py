"""Append-only publicly observed source evidence."""
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.screening_rules import operation,canonical
from rehab.quality_sx_notice_rules import SCHEMA

class RegionalWatchDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='quality_sx_watch':frappe.throw('陕西公开来源观察只能由受控任务追加。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard()
        if self.get_doc_before_save():frappe.throw('公开来源观察记录不能修改。',frappe.PermissionError)
        try:value=json.loads(self.content_json)
        except (ValueError,TypeError):frappe.throw('公开来源观察内容无效。')
        if value.get('schema')!=SCHEMA or canonical(value)!=self.content_json or digest(value)!=self.content_digest or self.status not in ('Completed','Partial'):
            frappe.throw('公开来源观察内容或摘要无效。')
    def on_trash(self,*args,**kwargs):frappe.throw('公开来源观察记录不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
