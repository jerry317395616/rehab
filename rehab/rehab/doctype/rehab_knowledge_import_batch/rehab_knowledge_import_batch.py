"""Immutable receipt for explicitly confirmed knowledge draft imports."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.knowledge_rules import canonical

_operation=ContextVar('rehab_knowledge_import_operation',default=None)
@contextmanager
def import_operation():
    token=_operation.set('create')
    try:yield
    finally:_operation.reset(token)

class RehabKnowledgeImportBatch(Document):
    def guard(self):
        if self.docstatus or _operation.get()!='create' or not self.is_new():
            frappe.throw('知识导入批次只可由工作台建立一次。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard()
        try:
            rows=json.loads(self.items_json)
            if self.actor!=frappe.session.user or not isinstance(rows,list) or not 1<=len(rows)<=20 or len(rows)!=self.item_count:raise ValueError()
            if canonical(rows)!=self.items_json or digest(rows)!=self.items_digest:raise ValueError()
            if any(not isinstance(r,dict) or set(r)!={'name','content_digest'} or not r['name'] or not r['content_digest'] for r in rows):raise ValueError()
            if len({r['name'] for r in rows})!=len(rows):raise ValueError()
        except (ValueError,TypeError,KeyError):frappe.throw('知识导入批次及摘要不一致。')
    def on_trash(self,*args,**kwargs):frappe.throw('知识导入记录须保留。',frappe.PermissionError)
    before_cancel=on_trash
    before_rename=on_trash
    before_discard=on_trash
    rename=on_trash
