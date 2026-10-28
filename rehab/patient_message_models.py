import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab import patient_message_rules as R

class PatientMessageReceipt(Document):
    def guard(self,*args,**kwargs):
        if operation()!='patient-message-receipt' or not self.is_new() or self.docstatus or self.actor!=frappe.session.user:frappe.throw('留言回执只能由实际接收人通过受控入口追加。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard()
        from rehab.patient_message_receipts import subject,current,allowed
        doc,grant,reader,patient,fingerprint=subject(self.message,False,True)
        if doc.recipient!=self.actor or (patient and self.action!='Read') or not allowed(reader):frappe.throw('留言回执参与方无效。',frappe.PermissionError)
        value,prior=current(doc,fingerprint)
        try:
            snapshot=R.verify(self)
            if self.source_digest!=fingerprint or self.prior_digest!=prior or snapshot!=R.advance(value,self.action,self.note or '',self.acted_at,doc.direction):raise ValueError('留言回执来源或状态不一致。')
            if any(self.get(k)!=doc.get(k) for k in ('access','patient','company','recipient')):raise ValueError('留言回执原始关联不一致。')
        except ValueError as error:frappe.throw(str(error))
    def on_trash(self,*args,**kwargs):frappe.throw('留言回执与处理历史须保留，不能改写、删除、取消或改名。',frappe.PermissionError)
    before_cancel=on_trash
    before_discard=on_trash
    before_rename=on_trash
