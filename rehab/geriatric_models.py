"""Controlled and retained geriatric records; no generic writes or deletion."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.geriatric_rules import normalize

_operation = ContextVar('rehab_geriatric_operation', default=None)

@contextmanager
def operation(action):
    token = _operation.set(action)
    try: yield
    finally: _operation.reset(token)

class Retained(Document):
    def on_trash(self, *args, **kwargs): frappe.throw('老年综合评估及其历史须保留。', frappe.PermissionError)
    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash

class RehabGeriatricAssessment(Retained):
    def validate(self):
        action = _operation.get(); old = self.get_doc_before_save()
        if self.docstatus: frappe.throw('评估须通过工作台处理。', frappe.PermissionError)
        if not old:
            if action != 'create' or self.status != 'Draft' or self.created_by != frappe.session.user or self.finalized_by or self.finalized_at:
                frappe.throw('评估须通过工作台创建。', frappe.PermissionError)
        else:
            if old.status != 'Draft' or action not in ('save','finalize') or self.status != ('Final' if action=='finalize' else 'Draft'):
                frappe.throw('已归档评估不可改写，请新建评估。', frappe.PermissionError)
            if (action=='finalize' and (self.finalized_by!=frappe.session.user or not self.finalized_at)) or (action=='save' and (self.finalized_by or self.finalized_at)):
                frappe.throw('归档人员或时间无效。', frappe.PermissionError)
            same(self, old, {'content_json','content_digest','status','finalized_by','finalized_at'})
        try:
            value = json.loads(self.content_json)
            if normalize(value, self.status=='Final') != value or digest(value) != self.content_digest:
                raise ValueError('评估内容摘要不一致。')
        except (ValueError, TypeError, KeyError) as e: frappe.throw(str(e))

class RehabGeriatricAssessmentEvent(Retained):
    def validate(self):
        if self.docstatus or not self.is_new() or _operation.get()!='event' or self.actor!=frappe.session.user:
            frappe.throw('评估事件只能由实际操作人追加。', frappe.PermissionError)
        try:
            value=json.loads(self.snapshot_json)
            if normalize(value, self.action=='finalize')!=value or digest(value)!=self.snapshot_digest:
                raise ValueError('评估历史摘要不一致。')
        except (ValueError, TypeError, KeyError) as e: frappe.throw(str(e))
