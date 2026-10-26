"""No generic import/save/share can create a financial hold or erase its history."""
import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.patient_portal_rules import canonical,digest
from rehab.insurance_reservation_rules import state_transition

STATE_FIELDS=('task','company','patient','rehab_order','insurance_case','coverage_link','coverage','qty','coverage_amount','currency','billing_uom','status','revision','created_by','created_at','invoice','invoice_line','content_digest')
def state(d):return {k:str(d.get(k)) if d.get(k) is not None else None for k in STATE_FIELDS}

class Protected(Document):
    def guard(self,*a,**kw):
        if self.docstatus or operation()!='insurance-reservation':frappe.throw('医保额度预留及回执只能由受控任务和实际财务事务维护。',frappe.PermissionError)
    before_validate=guard
    before_insert=guard
    def on_trash(self,*a,**kw):frappe.throw('医保预留及其回执须保留，不能删除、重命名或直接作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash

class ReservationDocument(Protected):
    def validate(self):
        self.guard();old=self.get_doc_before_save();value=json.loads(self.content_json)
        if canonical(value)!=self.content_json or digest(value)!=self.content_digest or digest(state(self))!=self.state_digest:frappe.throw('医保预留的冻结内容或实际状态摘要不一致。')
        from rehab.insurance_repricing import allowed
        reprice=allowed(old,self)
        try:
            if not reprice:state_transition(old.status if old else None,self.status)
        except ValueError as e:frappe.throw(str(e))
        if int(self.revision)!=(int(old.revision)+1 if old else 1):frappe.throw('医保预留版本必须连续且唯一。')
        if old and any(old.get(k)!=self.get(k) for k in ('task','company','patient','rehab_order')):frappe.throw('不能改写预留所属的实际治疗任务。')
        if old and old.status!='Released' and not reprice and any(old.get(k)!=self.get(k) for k in ('insurance_case','coverage_link','coverage','qty','coverage_amount','currency','billing_uom','created_by','created_at','content_json','content_digest')):frappe.throw('有效预留的来源及金额不能改写；须保留释放回执后重新核对。')
        if self.status=='Settled' and (not self.invoice or not self.invoice_line):frappe.throw('结转预留须关联真实已提交收费明细。')
        if self.status!='Settled' and (self.invoice or self.invoice_line):frappe.throw('未结转预留不能带入旧收费绑定。')

class ReservationEventDocument(Protected):
    def validate(self):
        self.guard();value=json.loads(self.payload_json)
        from rehab.insurance_repricing import check_event
        check_event(self,value)
        if self.get_doc_before_save() or canonical(value)!=self.payload_json or digest(value)!=self.payload_digest or self.actor!=frappe.session.user or self.event_key!=digest([self.reservation,int(self.revision)]):frappe.throw('医保预留回执不能伪造或改写。')
        row=frappe.db.get_value('Rehab Insurance Reservation',self.reservation,['task','revision','state_digest'],as_dict=True)
        if not row or row.task!=self.task or int(row.revision)!=int(self.revision) or row.state_digest!=digest(value['after']):frappe.throw('医保预留回执须对应已保存的真实状态转换。')
