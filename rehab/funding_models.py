"""Frozen dual-review administrative records; no generic save or import authority."""
import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.patient_portal_rules import canonical,digest
from rehab.funding_rules import TYPES,CONTROLS,EVENT,normalize,family,identity


class FundingDocument(Document):
    def guard(self,*a,**kw):
        if self.docstatus or operation()!='funding':frappe.throw('支付管控及原始回执只能通过受控双人核对入口维护。',frappe.PermissionError)
    before_validate=guard
    before_insert=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            value=json.loads(self.payload_json)
            if old or self.actor!=frappe.session.user or canonical(value)!=self.payload_json or digest(value)!=self.payload_digest or self.reference_doctype not in TYPES.values():frappe.throw('支付管控回执不能伪造或改写。')
            parent=frappe.get_doc(self.reference_doctype,self.reference_name)
            if value['after']['content_digest']!=parent.content_digest or value['after']['status']!=parent.status or self.company!=parent.company:frappe.throw('支付管控回执须对应同一事务中的真实状态。')
            return
        k=next(k for k,v in TYPES.items() if v==self.doctype);v=normalize(k,self.content_json);source=json.loads(self.source_json)
        if canonical(v)!=self.content_json or digest(v)!=self.content_digest or canonical(source)!=self.source_json or digest(source)!=self.source_digest or self.family!=family(k,v) or self.version_key!=digest([self.family,int(self.version)]):frappe.throw('支付管控冻结内容、来源或版本摘要不一致。')
        if k not in CONTROLS and self.mode!=source['info']['mode']:frappe.throw('支付分类必须来自已核对原始来源，不能另填自费或医保标志。')
        for key in ('company','valid_from','valid_to',*({'control':('mode','review_due_on','title'),'enforcement':('mode','review_due_on','title','history_scope'),'binding':('patient','rehab_order','insurance_case'),'allocation':('patient','treatment_task','coverage_link')}[k])):
            if str(self.get(key) or '')!=str(v[key]):frappe.throw('支付管控表头与原始范围不一致。')
        if not old:
            if self.status!='Draft' or self.created_by!=frappe.session.user or self.last_edited_by!=frappe.session.user:frappe.throw('须从实际登记的未审核草稿开始。')
        else:
            if identity(k,json.loads(old.content_json))!=identity(k,v):frappe.throw('原始机构、患者和实际业务对象不能改换。')
            transitions={('Draft','Draft'),('Draft','Pending Review'),('Pending Review','Verified'),('Pending Review','Rejected'),('Pending Review','Withdrawn'),('Verified','Withdrawn')}
            if (old.status,self.status) not in transitions:frappe.throw('支付管控状态转换无效。')
            mutable={'status','reviewer','submitted_at','reviewed_by','reviewed_at','review_note','withdraw_reason'}
            if old.status==self.status=='Draft':mutable|={'content_json','content_digest','source_json','source_digest','last_edited_by','mode','insurance_case','coverage_link','valid_from','valid_to','review_due_on','title','history_scope'}
            if any(str(old.get(df.fieldname) or '')!=str(self.get(df.fieldname) or '') for df in self.meta.fields if df.fieldname not in mutable):frappe.throw('已提交的支付管控原文和来源不能改写。')
        if self.status=='Pending Review' and (not self.reviewer or self.reviewer in (self.created_by,self.last_edited_by) or not self.submitted_at):frappe.throw('须指定另一名独立核对人。')
        if self.status in ('Verified','Rejected') and (not old or old.status!='Pending Review' or self.reviewed_by!=frappe.session.user or self.reviewed_by!=self.reviewer or self.reviewed_by in (self.created_by,self.last_edited_by) or not self.review_note or not self.reviewed_at):frappe.throw('须由指定独立核对人记录实际审核依据。')
        if self.status=='Withdrawn' and (not self.withdraw_reason or k=='allocation' and old and old.status=='Verified'):frappe.throw('须保留停止依据；已批准的实际服务分配应按原财务流程处理，不能撤销其审核历史。')
    def on_trash(self,*a,**kw):frappe.throw('支付管控版本和原始回执必须保留，不能删除、重命名或直接作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
