import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.screening_rules import operation
from rehab.quality_discovery_rules import CANDIDATE, REVIEW, valid_locator, source_type
from rehab.quality_manual_source_rules import method,source_note

class QualityDiscoveryDocument(Document):
    def guard(self):
        if self.docstatus or operation() != 'quality_discovery':
            frappe.throw('来源候选及复核记录只能通过质控工作台追加。', frappe.PermissionError)
    before_insert = guard
    before_validate = guard
    def validate(self):
        self.guard()
        if self.get_doc_before_save():
            frappe.throw('来源候选及复核记录不能修改。', frappe.PermissionError)
        if self.doctype == CANDIDATE:
            if not valid_locator(self.document_id,self.source_url) or digest(json.loads(self.extraction_json)) != self.extraction_digest:
                frappe.throw('来源候选摘要或地址不一致。')
            source_type(self.source_type)
            try:
                mode=method(self.get('capture_method'))
                if mode=='Provided Copy':source_note(self.get('source_note'))
                elif self.get('source_note'):raise ValueError('直接下载来源不能填写副本说明。')
            except ValueError as exc:frappe.throw(str(exc))
        elif self.doctype == REVIEW:
            if self.verdict not in ('Relevant', 'Not Relevant', 'Unclear'):
                frappe.throw('复核结论无效。')
            mode=frappe.db.get_value(CANDIDATE,self.candidate,'capture_method') or 'Fetched'
            if mode=='Provided Copy' and self.verdict=='Relevant' and not self.get('manual_verified'):
                frappe.throw('须由独立复核人确认副本与来源信息的人工核对。')
    def on_trash(self, *args, **kwargs):
        frappe.throw('来源候选及复核记录不能删除或重命名。', frappe.PermissionError)
    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash
