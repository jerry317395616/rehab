import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.followup_models import same
from rehab.insurance_coverage_rules import mutation_fields
from rehab.patient_portal_rules import canonical,digest
from rehab.economics_rules import POLICY,CLOSE,EVENT,normalize_policy,normalize_close


class EconomicsDocument(Document):
    def guard(self,*a,**kw):
        if self.docstatus or operation()!='economics':frappe.throw('运营核算规则及核对记录须通过受控独立审核入口操作。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            if old or self.actor!=frappe.session.user or self.reference_doctype not in (POLICY,CLOSE):frappe.throw('核算事件须按实际操作追加。')
            parent=frappe.get_doc(self.reference_doctype,self.reference_name)
            if parent.company!=self.company or parent.content_digest!=self.content_digest:frappe.throw('核算事件与原版本不一致。')
            return
        value=normalize_policy(json.loads(self.content_json)) if self.doctype==POLICY else normalize_close(json.loads(self.content_json));source=json.loads(self.source_json)
        if canonical(value)!=self.content_json or digest(value)!=self.content_digest or canonical(source)!=self.source_json or digest(source)!=self.source_digest:frappe.throw('核算冻结内容或原生来源摘要不一致。')
        fields=('company','title','valid_from','valid_to','review_due_on') if self.doctype==POLICY else ('company','starts_on','ends_on')
        if any(str(self.get(k) or '')!=str(value[k]) for k in fields) or self.version_key!=digest([self.family,self.version]):frappe.throw('核算版本身份与冻结内容不一致。')
        if self.family!=digest(['policy',self.company] if self.doctype==POLICY else ['close',self.company,str(self.starts_on),str(self.ends_on)]):frappe.throw('核算系列不能改换机构或期间。')
        if not self.family or not self.request_key or not self.request_digest:frappe.throw('核算版本缺少服务器身份依据。')
        accepted='Published' if self.doctype==POLICY else 'Verified'
        if not old:
            if self.status!='Draft' or self.created_by!=frappe.session.user or self.reviewed_at:frappe.throw('须从真实制定人未审核草稿开始。')
        else:
            try:mutable=mutation_fields(old.status,self.status,accepted,set())
            except ValueError as e:frappe.throw(str(e))
            same(self,old,mutable)
        if self.status=='Pending Review' and (not self.reviewer or self.reviewer==self.created_by or not self.submitted_at):frappe.throw('须指定另一名原生财务及康复管理审核人。')
        if self.status in (accepted,'Rejected') and (not old or old.status!='Pending Review' or self.reviewed_by!=self.reviewer or self.reviewed_by!=frappe.session.user or self.reviewed_by==self.created_by or not self.reviewed_at or not self.review_note):frappe.throw('须由指定独立审核人记录本次真实审核。')
        if self.status=='Withdrawn' and not self.withdraw_reason:frappe.throw('停止使用须保留真实依据。')
    def on_trash(self,*a,**kw):frappe.throw('运营核算版本、核对及事件须保留，不能删除、作废或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
