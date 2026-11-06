"""Private document versions and append-only evidence. No generic CRUD access."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest

_operation=ContextVar('rehab_document_v10_operation',default=False)
KINDS={'Communication','Consent','DocumentIndex','AccessRequest','SignatureRequest','SignatureEvidence','SignatureVerification','PatientCapture','TerminalSession','ArchiveRequest','ArchiveTicket','DocumentRevision','Output','QCCheck','QCHit','QCExclusion','QCIssue','QCRule','QCTrial','QCReport','QCPackage'}
EDITABLE={'Draft','Returned','Assigned','Unassigned','In Progress','Pending','Queued','Running','Partial','Failed','Unknown','Open','Requested','Pending Review','Not Configured'}
@contextmanager
def controlled():
    token=_operation.set(True)
    try:yield
    finally:_operation.reset(token)
def no_query(user=None):return '1=0'
def permission(*args,**kwargs):return bool(_operation.get())
class DocumentRecord(Document):
    def validate(self):
        if not _operation.get():frappe.throw('文书与质控须通过受控业务入口办理。',frappe.PermissionError)
        if self.kind not in KINDS:frappe.throw('文书与质控记录类别无效。')
        value=json.loads(self.content_json)
        if not isinstance(value,dict) or digest(value)!=self.content_digest:frappe.throw('正文与版本摘要不一致。')
        old=self.get_doc_before_save()
        if old:
            for field in ('kind','company','patient','encounter_key','patient_episode','source_doctype','source_name','root_record','previous_record','revision','author'):
                if self.get(field)!=old.get(field):frappe.throw('原患者、来源与版本关联不能更换。')
            if old.status not in EDITABLE and self.content_json!=old.content_json:frappe.throw('冻结正文与证据不能覆盖，请建立修订或追加回执。')
        elif self.author!=frappe.session.user:frappe.throw('不能冒用文书作者身份。',frappe.PermissionError)
    def on_trash(self,*args,**kwargs):frappe.throw('文书、证据与版本历史不能删除或重命名。',frappe.PermissionError)
    before_cancel=on_trash
    before_rename=on_trash
    before_discard=on_trash
class DocumentAppend(Document):
    def guard(self):
        if not _operation.get() or not self.is_new() or self.actor!=frappe.session.user:frappe.throw('事件与回执只允许本人受控追加。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    on_trash=DocumentRecord.on_trash
    before_cancel=on_trash
    before_rename=on_trash
