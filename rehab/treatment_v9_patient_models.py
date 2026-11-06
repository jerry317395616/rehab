from contextlib import contextmanager
from contextvars import ContextVar
import frappe
from frappe.model.document import Document
from rehab.patient_portal_rules import digest

_operation=ContextVar('rehab_arrival_delegation_operation',default=False)
@contextmanager
def controlled():
    value=_operation.set(True)
    try:yield
    finally:_operation.reset(value)

def no_query(user=None):return '1=0'
def permission(*args,**kwargs):return False

class ArrivalDelegation(Document):
    def validate(self):
        if not _operation.get():frappe.throw('代办授权仅允许本人受控办理。',frappe.PermissionError)
        if self.kind not in ('Grant','Pass') or self.status not in ('Active','Issued','Revoked','Redeemed','Replaced'):frappe.throw('代办状态无效。')
        if digest(frappe.parse_json(self.content_json))!=self.content_digest:frappe.throw('代办依据摘要不一致。')
        before=self.get_doc_before_save()
        if before:
            for key in ('kind','access','patient','company','treatment_task','patient_user','caregiver','station','expires_at','created_by','delegation','content_json','content_digest','token_hash','nonce','request_key','request_digest'):
                if self.get(key)!=before.get(key):frappe.throw('原授权、参与人和到诊码依据不可覆盖。')
            allowed={'Active':{'Revoked'},'Issued':{'Redeemed','Replaced','Revoked'}}
            if self.status not in allowed.get(before.status,set()):frappe.throw('原代办记录状态不可重写。')
        elif self.created_by!=frappe.session.user:frappe.throw('必须保留真实本人操作身份。',frappe.PermissionError)
    def on_trash(self,*args,**kwargs):frappe.throw('代办授权及行政签到历史持续保留。',frappe.PermissionError)
    before_cancel=on_trash
    before_rename=on_trash

class ArrivalDelegationEvent(Document):
    def before_validate(self):
        if not _operation.get() or not self.is_new() or self.actor!=frappe.session.user:
            frappe.throw('代办事件仅允许真实操作者受控追加。',frappe.PermissionError)
    before_insert=before_validate
    on_trash=ArrivalDelegation.on_trash
    before_cancel=on_trash
    before_rename=on_trash
