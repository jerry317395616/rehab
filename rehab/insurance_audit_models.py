import re
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.insurance_audit_rules import ACCESS,SECTIONS
from rehab.insurance_action_rules import TYPES


class InsuranceAuditAccess(Document):
    def guard(self,*a,**kw):
        from rehab.insurance_audit_api import access
        access()
        if operation()!='insurance-audit' or not self.is_new() or self.docstatus:frappe.throw('审计查看记录只能由受保护的读取流程追加。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard()
        if self.doctype!=ACCESS or self.actor!=frappe.session.user or not self.event_time or not self.purpose or self.page_number<1:frappe.throw('须保留实际审计人、用途、时间和完整分页身份。')
        if any(not re.fullmatch('[0-9a-f]{64}',self.get(k) or '') for k in ('response_digest','request_key','request_digest')):frappe.throw('审计查看记录缺少完整的请求及响应摘要。')
        if self.operation=='Index':
            if self.section!='index' or self.insurance_check or self.check_payload_digest:frappe.throw('审计检索不能伪装成具体证据查看。')
        elif self.operation=='Section' and self.section in SECTIONS and self.insurance_check:
            c=frappe.get_doc(TYPES['check'],self.insurance_check)
            if (c.company,c.patient,c.payload_digest)!=(self.company,self.patient,self.check_payload_digest):frappe.throw('审计查看须绑定原患者、机构及未改写的核验回执。')
        else:frappe.throw('审计查看操作不受支持。')
    def on_trash(self,*a,**kw):frappe.throw('审计查看记录不能修改、删除、改名或作废。',frappe.PermissionError)
    before_cancel=on_trash
    before_rename=on_trash
    before_discard=on_trash
