"""Immutable adapter evidence is private and created only by the bound adapter."""
import json
from contextlib import contextmanager
from contextvars import ContextVar
import frappe
from frappe.model.document import Document
from rehab.adapter_proof_rules import payload
from rehab.patient_portal_rules import canonical,digest

_operation=ContextVar('rehab_adapter_proof_operation',default=None)


@contextmanager
def operation(kind):
    token=_operation.set(kind)
    try:yield
    finally:_operation.reset(token)


class AdapterProofDocument(Document):
    def allowed(self):
        if self.docstatus or _operation.get()!='issue':frappe.throw('适配器证明只能通过原业务办理。',frappe.PermissionError)
    before_insert=allowed
    before_validate=allowed
    def validate(self):
        self.allowed()
        if not self.is_new():frappe.throw('适配器证明不可覆盖。',frappe.PermissionError)
        value=payload(json.loads(self.payload_json))
        if self.payload_json!=canonical(value) or self.payload_digest!=digest(value):frappe.throw('适配器证明原文摘要不一致。')
        if any(str(self.get(k))!=str(value[k]) for k in ('scope','company','patient','source_doctype','source_name','source_digest','actor','party')):frappe.throw('适配器证明范围与原文不一致。')
        if self.identity_key!=digest([value[k] for k in ('scope','site','company','patient','source_doctype','source_name','source_digest','actor','party')]):frappe.throw('适配器证明唯一来源不一致。')
        from rehab.demo_signature_provider import verify_proof
        verify_proof(self)
    def on_trash(self,*args,**kwargs):frappe.throw('适配器证明和原业务历史须保留。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash


def no_query(user=None):return '1=0'
def no_permission(doc,ptype='read',user=None,**kwargs):return False
