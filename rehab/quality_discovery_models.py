import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.screening_rules import operation
from rehab.quality_discovery_rules import CANDIDATE, REVIEW, valid_locator, source_type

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
        elif self.doctype == REVIEW:
            if self.verdict not in ('Relevant', 'Not Relevant', 'Unclear'):
                frappe.throw('复核结论无效。')
    def on_trash(self, *args, **kwargs):
        frappe.throw('来源候选及复核记录不能删除或重命名。', frappe.PermissionError)
    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash
