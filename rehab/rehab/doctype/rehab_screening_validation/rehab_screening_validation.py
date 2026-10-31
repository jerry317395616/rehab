"""Permission-restricted validation receipts; ordinary writes are refused."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.screening_rules import canonical
from rehab.screening_validation_rules import labels, summarize

_action=ContextVar('rehab_screening_validation_action',default=None)
@contextmanager
def operation(action):
    token=_action.set(action)
    try:yield
    finally:_action.reset(token)

class RehabScreeningValidation(Document):
    def guard(self):
        if self.docstatus or _action.get() not in ('create','review','withdraw'):
            frappe.throw('请通过筛查验证工作台操作。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        try:
            snapshot=json.loads(self.snapshot_json)
            if canonical(snapshot)!=self.snapshot_json or digest(snapshot)!=self.snapshot_digest:raise ValueError()
            if (snapshot['company'],snapshot['rule'])!=(self.company,self.rule):raise ValueError()
        except (ValueError,KeyError,TypeError):frappe.throw('筛查验证来源摘要不一致。')
        if old:
            if old.status!='Pending':frappe.throw('已完成或撤回的筛查验证不可修改。')
            if _action.get()=='review':
                same(self,old,{'status','labels_json','result_json','reviewed_at'})
                if self.status!='Reviewed' or not self.reviewed_at or self.reviewer!=frappe.session.user or not self.labels_json or not self.result_json:frappe.throw('须由指定审核人完成参考判断。')
                try:
                    for field in ('labels_json','result_json'):
                        value=json.loads(self.get(field))
                        if canonical(value)!=self.get(field):raise ValueError()
                    samples=snapshot['samples'];reference=labels(json.loads(self.labels_json),[row['admission'] for row in samples])
                    if json.loads(self.result_json)!=summarize(samples,reference):raise ValueError()
                except (ValueError,TypeError,KeyError):frappe.throw('参考判断格式或统计结果无效。')
            elif _action.get()=='withdraw':
                same(self,old,{'status','withdrawn_by','withdrawn_at','withdraw_reason'})
                if self.status!='Withdrawn' or self.withdrawn_by!=frappe.session.user or not self.withdrawn_at or not self.withdraw_reason:frappe.throw('撤回须记录实际人员和原因。')
            else:frappe.throw('不能改写已有筛查验证。')
        elif _action.get()!='create' or self.status!='Pending' or self.actor!=frappe.session.user or self.reviewer==self.actor:
            frappe.throw('筛查验证须由不同人员建立和审核。')
    def on_trash(self,*args,**kwargs):frappe.throw('筛查验证记录须保留。',frappe.PermissionError)
    before_cancel=on_trash
    before_rename=on_trash
    before_discard=on_trash
    rename=on_trash
