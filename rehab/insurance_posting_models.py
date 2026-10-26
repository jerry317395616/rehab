"""No generic save, import, delete or sharing can mint a completed posting receipt."""
import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.patient_portal_rules import canonical,digest


class PostingDocument(Document):
    def guard(self,*args,**kw):
        if self.docstatus or operation()!='insurance-posting':frappe.throw('保障过账回执只能由真实原生过账事务自动追加。',frappe.PermissionError)
    before_validate=guard
    before_insert=guard
    def validate(self):
        self.guard();value=json.loads(self.payload_json)
        if self.get_doc_before_save() or self.payload_json!=canonical(value) or self.payload_digest!=digest(value) or self.actor!=frappe.session.user:frappe.throw('保障过账回执的原始内容或实际身份无效。')
        if value['schema']!='rehab-insurance-posting-v1' or value['actor']!=self.actor or value['action']!=self.action or value['invoice']['name']!=self.invoice or value['invoice']['company']!=self.company or value['invoice']['patient']!=self.patient or self.posting_key!=digest([self.invoice,self.action,self.coverage]) or self.coverage not in {r['coverage'] for r in value['pools']}:frappe.throw('保障回执与真实发票、机构或过账动作不一致。')
        state=frappe.db.get_value('Sales Invoice',self.invoice,'docstatus')
        if state!=(1 if self.action=='Submit' else 2):frappe.throw('保障回执不能早于实际发票状态完成。')
    def on_trash(self,*args,**kw):frappe.throw('保障过账回执不能修改、删除、重命名或直接作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
