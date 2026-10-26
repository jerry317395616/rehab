import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.patient_portal_rules import canonical,digest
from rehab.insurance_action_rules import TYPES


class InsuranceActionDocument(Document):
    def guard(self,*a,**kw):
        if operation()!='insurance-action' or not self.is_new() or self.docstatus:frappe.throw('实时医保核验回执只能由受控业务流程追加，不能直接修改或作废。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard()
        required={'fingerprint',*({'request_key','request_digest','payload_json','payload_digest'} if self.doctype==TYPES['check'] else {'request_key','request_digest','identity_key'} if self.doctype==TYPES['ack'] else {'identity_key'})}
        if any(not self.get(k) for k in required):frappe.throw('实时医保回执须保留完整的服务器身份、请求及原始摘要。')
        if self.actor!=frappe.session.user or not self.event_time:frappe.throw('实时核验回执须保留真实人员及本次时间。')
        if self.doctype==TYPES['check']:
            v=json.loads(self.payload_json)
            from rehab.insurance_action_sources import fingerprint
            if v['schema']!='rehab-insurance-action-v1' or canonical(v)!=self.payload_json or digest(v)!=self.payload_digest or fingerprint(v)!=self.fingerprint or (v['company'],v['patient'],v['actor'],v['stage'],v['result']['status'],v['control']['name'],v['intent']['doctype'],v['intent']['name'])!=(self.company,self.patient,self.actor,self.stage,self.status,self.control,self.source_type,self.source_name) or v['result']['clinical_execution_authorized']:frappe.throw('实时核验原始范围、身份、条件或摘要不一致。')
        else:
            c=frappe.get_doc(TYPES['check'],self.insurance_check)
            if (c.company,c.patient,c.actor,c.fingerprint)!=(self.company,self.patient,self.actor,self.fingerprint):frappe.throw('实际业务或确认须对应同一人员、患者和未改写的原回执。')
            if self.doctype==TYPES['ack']:
                if c.status!='Risk' or not self.reason or self.identity_key!=digest([c.name,self.actor]):frappe.throw('仅提示级原回执可以保留本人风险确认。')
            else:
                if c.status not in ('Pass','Risk','Self Pay'):frappe.throw('阻断、未知或未适用的医保回执不能用于业务保存。')
                if c.status=='Risk':
                    a=frappe.get_doc(TYPES['ack'],self.acknowledgement)
                    if a.insurance_check!=c.name or a.actor!=self.actor or a.fingerprint!=self.fingerprint:frappe.throw('实际操作须有本人对本次一致来源的风险确认。')
    def on_trash(self,*a,**kw):frappe.throw('实时核验、本人确认及实际使用回执须留存，不可删除、改名或作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
