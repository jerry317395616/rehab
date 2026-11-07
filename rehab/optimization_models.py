"""Retained plan snapshots; only scheduling APIs may create or modify a run."""
import frappe
from frappe.model.document import Document
from contextlib import contextmanager
from contextvars import ContextVar
from rehab.assessment_rules import digest

operation=ContextVar('rehab_optimization_operation',default=None)


@contextmanager
def optimization_operation(action):
    token=operation.set(action)
    try:yield
    finally:operation.reset(token)


def request_values(doc):
    return [{key:str(row.get(key) or '') for key in ('rehab_order','patient','requested_count','duration','order_modified','order_digest','risk_digest')}
        for row in doc.requests]


def run_digest(doc):
    keys=('company','operator','status','plan_kind','starts_on','ends_on','policy_json','request_payload_digest','input_snapshot','result_json','task_names','close_reason')
    if doc.get('optimization_rule'):keys+=('optimization_rule',)
    return digest({'fields':{key:str(doc.get(key) or '') for key in keys},'orders':request_values(doc)})


class SchedulingRunDocument(Document):
    def validate(self):
        action=operation.get()
        if action not in ('preview','adjust','apply','cancel'):frappe.throw('排程方案须从智能排程工作台操作。',frappe.PermissionError)
        old=self.get_doc_before_save()
        if self.docstatus or (old and old.status in ('Applied','Cancelled')):frappe.throw('已保存或取消的方案不可改写。',frappe.PermissionError)
        if self.content_digest!=run_digest(self):frappe.throw('排程方案摘要不一致。')
        if old:
            if request_values(old)!=request_values(self):frappe.throw('原始申请医嘱、次数及版本不能改写。',frappe.PermissionError)
            mutable={'status','plan_kind','result_json','content_digest','applied_by','applied_at','task_names','close_reason','requests'}
            for field in self.meta.fields:
                if field.fieldname not in mutable and old.get(field.fieldname)!=self.get(field.fieldname):
                    frappe.throw('原始排程申请与计算输入不能改写，请新建方案。',frappe.PermissionError)

    def on_trash(self,*args,**kwargs):frappe.throw('排程方案须保留追溯，不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_discard=on_trash
