"""Durable local reconciliation intent. Never an invoice or a HIS success receipt."""
import frappe
from frappe.utils import now_datetime
from rehab import treatment_v9_store as S, execution_api as E

def current(task):
    rows=S.records(['FeeIntent'],{'source_doctype':'Rehab Treatment Task','source_name':task},limit=2)['rows']
    if len(rows)>1:frappe.throw('本次执行存在多个费用核对意图，请按原流水核对。')
    return rows[0] if rows else None

def register(task_name):
    task,order,run=E._read(task_name,True);E._own(task,run)
    if run.status not in ('Ended','Interrupted'):frappe.throw('费用核对意图只能关联已保存的实际结束或中断。')
    previous=current(task.name)
    if previous:
        if previous['content']['execution']!=run.name or previous['content']['end_digest']!=run.end_request_digest:
            frappe.throw('原执行费用核对来源不一致。')
        return previous
    value=dict(execution=run.name,end_digest=run.end_request_digest,task=task.name,order=order.name,
        order_digest=order.order_digest,actual_start=str(run.actual_start),actual_end=str(run.actual_end),
        amount=str(run.amount),unit=run.unit,actual_actor=run.actor,created_at=str(now_datetime()),
        disposition='Partial Execution Review' if run.status=='Interrupted' else 'Awaiting Clinical Signature',
        amount_source='Actual Execution',price=None,currency=None,invoice=None,his_request=None,his_receipt=None,
        billed=False,sent=False,signature_verified=False,
        note='本地待核对意图，未计费、未发送HIS。须核对正式签署、价格与原账务后由费用业务办理。')
    doc=S.create('FeeIntent','本次执行费用核对意图',value,task.company,task.patient,run.encounter_key,run.episode,
        'Rehab Treatment Task',task.name,responsible=run.actor,status='Pending Review' if run.status=='Interrupted' else 'Pending Signature')
    return S.public(doc)
