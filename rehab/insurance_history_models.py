import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.patient_portal_rules import canonical,digest
from rehab.insurance_history_rules import source_kind,SCHEMA


class InsuranceHistory(Document):
    def guard(self,*a,**kw):
        if operation()!='insurance-history' or not self.is_new() or self.docstatus:frappe.throw('历史来源封存只能由受控采集入口建立，不可直接修改、导入或作废。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();source_kind(self.source_kind);h=json.loads(self.history_json);e=json.loads(self.evidence_json)
        if h['schema']!=SCHEMA or canonical(h)!=self.history_json or digest(h)!=self.history_digest or canonical(e)!=self.evidence_json or digest(e)!=self.evidence_digest or canonical(h['counts'])!=self.counts_json:frappe.throw('历史封存内容、计数及摘要不一致。')
        if (h['company'],h['patient'])!=(self.company,self.patient) or int(h['source_complete'])!=int(self.source_complete) or self.captured_by!=frappe.session.user or not self.captured_at:frappe.throw('历史封存必须保留本次真实患者、机构和采集人。')
    def on_trash(self,*a,**kw):frappe.throw('历史来源封存须保留，不能删除、重命名或直接作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
