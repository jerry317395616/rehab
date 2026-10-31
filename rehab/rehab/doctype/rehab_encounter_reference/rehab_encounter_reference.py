import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.encounter_reference_rules import operation,identifier,lookup,unique,source_identity
from rehab.followup_models import same
from rehab.followup_rules import canonical

class RehabEncounterReference(Document):
    def guard(self):
        if self.docstatus or operation() not in ('create','verify','withdraw'):
            frappe.throw('就诊号关联只能通过受控核对流程维护。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        identifier(self.reference_system,'来源系统',100);identifier(self.reference_value,'就诊号',100)
        source=source_identity(json.loads(self.source_json))
        if canonical(source)!=self.source_json or digest(source)!=self.source_digest or any(str(self.get(k) or '')!=source[k] for k in ('inpatient_record','patient','company')):
            frappe.throw('就诊号关联的原始住院身份或摘要不一致。')
        if self.lookup_digest!=lookup(self.reference_value):frappe.throw('就诊号检索摘要不一致。')
        if not old:
            if operation()!='create' or self.status!='Draft' or self.created_by!=frappe.session.user or self.active_key or self.verified_by or self.withdrawn_by:
                frappe.throw('关联须从本人未审核草稿建立。')
        else:
            mutable={'status','verified_by','verified_at','verification_note','active_key'} if operation()=='verify' else {'status','withdrawn_by','withdrawn_at','withdrawal_note','active_key'}
            same(self,old,mutable)
            if operation()=='verify' and (old.status!='Draft' or self.status!='Verified' or self.verified_by!=frappe.session.user or self.verified_by==self.created_by or not self.verified_at or not self.verification_note):
                frappe.throw('须由登记人以外的临床人员核对原始依据。')
            if operation()=='withdraw' and (old.status not in ('Draft','Verified') or self.status!='Withdrawn' or self.withdrawn_by!=frappe.session.user or not self.withdrawn_at or not self.withdrawal_note):
                frappe.throw('停用须记录实际人员、时间及原因。')
        if (self.active_key or None)!=(unique(self.company,self.reference_system,self.reference_value) if self.status=='Verified' else None):frappe.throw('当前有效的就诊号关联键不一致。')
    def on_trash(self,*args,**kwargs):frappe.throw('就诊号核对历史不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
