"""Private clinical workspace records; only bounded, audited API commands can write."""
from contextlib import contextmanager
from contextvars import ContextVar
import frappe
from frappe.model.document import Document
from rehab.clinical_v8_rules import KINDS,STATES,object_value
from rehab.assessment_rules import digest

_operation=ContextVar('rehab_clinical_v8_operation',default=False)


@contextmanager
def controlled():
    token=_operation.set(True)
    try:yield
    finally:_operation.reset(token)


def no_query(user=None):return '1=0'
def permission(*args,**kwargs):return bool(_operation.get())


class ClinicalRecord(Document):
    def validate(self):
        if not _operation.get():frappe.throw('诊疗业务须通过本人受控流程办理。',frappe.PermissionError)
        if self.kind not in KINDS or self.status not in STATES:frappe.throw('诊疗记录类别或状态无效。')
        value=object_value(self.content_json)
        if self.content_digest!=digest(value):frappe.throw('诊疗内容与版本摘要不一致。')
        old=self.get_doc_before_save()
        if old:
            for field in ('kind','company','patient','encounter_key','patient_episode','source_doctype','source_name','root_record','previous_record','revision','author'):
                if self.get(field)!=old.get(field):frappe.throw('诊疗记录的患者、就诊与版本关联不能改绑。')
            if old.status not in ('Draft','Returned','Scheduled','In Progress','Assigned') and self.content_json!=old.content_json:frappe.throw('已提交版本内容不可覆盖，请建立新的修订版本。')
        elif self.author!=frappe.session.user:frappe.throw('不能伪造诊疗记录作者。',frappe.PermissionError)

    def on_trash(self,*args,**kwargs):frappe.throw('临床版本与协作依据须保留，不能删除或重命名。',frappe.PermissionError)
    before_cancel=on_trash
    before_rename=on_trash
    before_discard=on_trash


class ClinicalAppend(Document):
    def guard(self):
        if not _operation.get() or not self.is_new() or self.actor!=frappe.session.user:frappe.throw('诊疗事件与回执仅允许本人受控追加。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    on_trash=ClinicalRecord.on_trash
    before_rename=on_trash
    before_cancel=on_trash
