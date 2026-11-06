"""Private append-audited records owned entirely by the rehab app."""
from contextlib import contextmanager
from contextvars import ContextVar
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.treatment_v9_rules import KINDS,STATES,EDITABLE,object_value

_operation=ContextVar('rehab_treatment_v9_operation',default=False)
@contextmanager
def controlled():
    token=_operation.set(True)
    try:yield
    finally:_operation.reset(token)
def no_query(user=None):return '1=0'
def permission(*args,**kwargs):return bool(_operation.get())

class TreatmentRecord(Document):
    def validate(self):
        if not _operation.get():frappe.throw('请通过治疗管理受控业务入口操作。',frappe.PermissionError)
        if self.kind not in KINDS or self.status not in STATES:frappe.throw('治疗记录类别或状态无效。')
        if self.content_digest!=digest(object_value(self.content_json)):frappe.throw('治疗记录摘要不一致。')
        old=self.get_doc_before_save()
        if old:
            for field in ('kind','company','patient','encounter_key','patient_episode','source_doctype','source_name','root_record','previous_record','revision','author'):
                if self.get(field)!=old.get(field):frappe.throw('患者、就诊、原始来源与版本关系不可改绑。')
            mutable=old.status in EDITABLE or self.kind=='Arrival' and old.status=='Cancelled'
            if not mutable and self.content_json!=old.content_json:frappe.throw('已提交内容须保留原版，请创建独立修订。')
        elif self.author!=frappe.session.user:frappe.throw('不能代他人记录治疗事实。',frappe.PermissionError)
    def on_trash(self,*args,**kwargs):frappe.throw('治疗记录、责任及操作历史须持续保留。',frappe.PermissionError)
    before_cancel=on_trash
    before_rename=on_trash
    before_discard=on_trash

class TreatmentAppend(Document):
    def guard(self):
        if not _operation.get() or not self.is_new() or self.actor!=frappe.session.user:
            frappe.throw('治疗事件及回执仅允许本人受控追加。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    on_trash=TreatmentRecord.on_trash
    before_rename=on_trash
    before_cancel=on_trash
