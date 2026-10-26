import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.patient_portal_rules import canonical,digest


class InsuranceCheckDocument(Document):
    def guard(self,*a,**kw):
        if operation()!='insurance-check' or not self.is_new() or self.docstatus:frappe.throw('规则核验及确认回执仅可由受控入口追加，不可直接修改或作废。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard()
        if self.doctype=='Rehab Insurance Check':
            v=json.loads(self.payload_json);e=json.loads(self.evidence_json)
            if v['schema']!='rehab-insurance-check-v1' or canonical(v)!=self.payload_json or digest(v)!=self.payload_digest or canonical(e)!=self.evidence_json or digest(e)!=self.evidence_digest:frappe.throw('规则核验回执或来源摘要不一致。')
            a=v['anchor']
            if (a['company'],a['patient'],a['kind'],a['name'],v['stage'],v['result']['status'])!=(self.company,self.patient,self.source_kind,self.source_name,self.stage,self.status) or self.checked_by!=frappe.session.user or not self.checked_at:frappe.throw('规则回执须保留真实来源、结果及本次操作人。')
            if v['result']['clinical_execution_authorized']:frappe.throw('医保核验回执不能授予临床执行权限。')
        else:
            d=frappe.get_doc('Rehab Insurance Check',self.insurance_check)
            if (self.company,self.patient,self.fingerprint)!=(d.company,d.patient,d.fingerprint) or d.status!='Risk' or self.confirmed_by!=frappe.session.user or not self.confirmed_at or not self.reason or self.identity_key!=digest([d.name,self.confirmed_by]):frappe.throw('风险确认须对应原提示级回执及真实确认人。')
    def on_trash(self,*a,**kw):frappe.throw('规则核验及确认回执须留存，不能删除、重命名或直接作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
