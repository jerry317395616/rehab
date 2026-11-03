"""Explicit outpatient screening cases and immutable source snapshots."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same

_action=ContextVar('rehab_outpatient_screening_operation',default=None)
@contextmanager
def operation(value):
    token=_action.set(value)
    try:yield
    finally:_action.reset(token)

class Retained(Document):
    def on_trash(self,*args,**kwargs):frappe.throw('门诊筛查及其来源记录须保留。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash

class RehabOutpatientScreeningCase(Retained):
    def validate(self):
        action=_action.get();old=self.get_doc_before_save()
        if self.docstatus:frappe.throw('门诊筛查须通过工作台操作。',frappe.PermissionError)
        if not old:
            if action!='screen' or self.status!='New' or self.reviewed_by or self.tasks_json:
                frappe.throw('门诊筛查须来自实际匹配。',frappe.PermissionError)
        else:
            mutable={'rematch':{'status'},'review':{'status','reviewed_by','reviewed_at','review_note','review_digest'},'assign':{'status','tasks_json'}}
            if action not in mutable:frappe.throw('门诊筛查须通过工作台操作。',frappe.PermissionError)
            same(self,old,mutable[action])
            if action=='rematch' and (old.status not in ('Confirmed','Dismissed') or self.status!='New'):
                frappe.throw('当前筛查不能重新进入待复核。')
            if action=='review' and (old.status=='Assigned' or self.status not in ('Confirmed','Dismissed') or self.reviewed_by!=frappe.session.user or not self.review_note or not self.reviewed_at or not self.review_digest):
                frappe.throw('门诊筛查复核不完整。')
            if action=='assign' and (old.status!='Confirmed' or self.status!='Assigned' or not self.tasks_json):
                frappe.throw('仅已复核的门诊筛查可以分派评估。')

class RehabOutpatientScreeningEvent(Retained):
    def validate(self):
        if self.docstatus or not self.is_new() or _action.get()!='event' or self.actor!=frappe.session.user:
            frappe.throw('门诊筛查事件只能由实际操作人追加。',frappe.PermissionError)
        try:
            source=json.loads(self.source_json)
            case=frappe.get_doc('Rehab Outpatient Screening Case',self.screening_case)
            if digest(source)!=self.source_digest or source.get('encounter')!=case.patient_encounter or source.get('patient')!=case.patient or source.get('company')!=case.company or self.rule!=case.rule:
                raise ValueError('门诊筛查来源快照不一致。')
            if (source.get('vital') or {}).get('name')!=(self.source_vital or None):raise ValueError('门诊体征来源不一致。')
        except (ValueError,TypeError):frappe.throw('门诊筛查来源快照不一致。')
