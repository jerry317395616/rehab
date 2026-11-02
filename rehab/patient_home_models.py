"""Retained clinician-authored home plans and attributed feedback."""
from contextlib import contextmanager
from contextvars import ContextVar
import frappe
from frappe.model.document import Document
from rehab.patient_portal_rules import digest

_action=ContextVar('rehab_home_training_operation',default=None)
@contextmanager
def operation(value):
    token=_action.set(value)
    try:yield
    finally:_action.reset(token)

CONTENT=('patient','company','encounter_key','title','instructions','frequency','precautions','starts_on','ends_on','assigned_to')
def plan_digest(doc):return digest({k:str(doc.get(k) or '') for k in CONTENT})

class Retained(Document):
    def on_trash(self,*args,**kwargs):frappe.throw('家庭训练记录保留历史，不能删除、改名或直接作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash

class RehabHomeTrainingPlan(Retained):
    def validate(self):
        action=_action.get();old=self.get_doc_before_save()
        if self.is_new():
            if action!='create' or self.status!='Draft' or self.created_by!=frappe.session.user or self.activated_at or self.closed_at:
                frappe.throw('家庭训练计划只能由本人建立草稿。',frappe.PermissionError)
        else:
            if not old or action not in ('edit','activate','close'):
                frappe.throw('家庭训练计划须通过工作台操作。',frappe.PermissionError)
            for k in ('patient','company','encounter_key','created_by','created_at','request_key','request_digest'):
                if str(self.get(k) or '')!=str(old.get(k) or ''):frappe.throw('计划身份和来源不能修改。',frappe.PermissionError)
            if action in ('edit','activate') and (old.status!='Draft' or self.status!=('Draft' if action=='edit' else 'Active')):
                frappe.throw('当前计划状态不允许此操作。')
            if action=='close' and (old.status!='Active' or self.status!='Closed'):
                frappe.throw('仅进行中的计划可以结束。')
            if action in ('activate','close') and any(str(self.get(k) or '')!=str(old.get(k) or '') for k in CONTENT):
                frappe.throw('确认或结束不能同时改变训练内容。')
            if action=='close' and (not self.closed_at or self.closed_by!=frappe.session.user or not self.close_reason):
                frappe.throw('结束计划须记录实际操作人、时间和原因。')
            if action=='activate' and (not self.activated_at or self.activated_by!=frappe.session.user):
                frappe.throw('确认计划须记录实际操作人和时间。')
        if self.content_digest!=plan_digest(self):frappe.throw('训练计划内容摘要不一致。')

class RehabHomeTrainingRecord(Retained):
    def validate(self):
        if not self.is_new() or _action.get()!='record' or self.recorded_by!=frappe.session.user:
            frappe.throw('训练反馈只能由实际记录人员追加，不能改写。',frappe.PermissionError)
        p=frappe.get_doc('Rehab Home Training Plan',self.plan)
        if (self.patient,self.company,self.encounter_key)!=(p.patient,p.company,p.encounter_key):
            frappe.throw('反馈的患者、机构和就诊须与原计划一致。')

class RehabHomeTrainingEvent(Retained):
    def validate(self):
        if not self.is_new() or _action.get()!='event' or self.actor!=frappe.session.user:
            frappe.throw('家庭训练操作历史只能由受控流程追加。',frappe.PermissionError)
