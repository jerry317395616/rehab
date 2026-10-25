"""Frozen administrative evidence; independent review is not electronic CA verification."""
import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.followup_models import same
from rehab.insurance_rules import POLICY,CREDENTIAL,EVENT,canonical,digest,normalize_policy,normalize_credential
from rehab.insurance_case_rules import SCOPE,CASE


class InsuranceDocument(Document):
    def guard(self,*args,**kw):
        if self.docstatus or operation()!='insurance-config':frappe.throw('医保配置仅可通过受控目录及核验流程操作。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard

    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            if old or self.actor!=frappe.session.user or self.reference_doctype not in (POLICY,CREDENTIAL,SCOPE,CASE):frappe.throw('医保事件只能按实际操作追加。')
            parent=frappe.get_doc(self.reference_doctype,self.reference_name)
            if self.company!=parent.company or self.content_digest!=parent.content_digest:frappe.throw('医保事件与原始机构或版本不一致。')
            return
        value=normalize_policy(self.content_json) if self.doctype==POLICY else normalize_credential(self.content_json)
        if self.content_json!=canonical(value) or self.content_digest!=digest(value):frappe.throw('医保原始配置摘要不一致。')
        source=json.loads(self.source_json)
        if self.source_json!=canonical(source) or self.source_digest!=digest(source):frappe.throw('医保来源摘要不一致。')
        fields=('company','payor','jurisdiction','title','valid_from','valid_to','review_due_on') if self.doctype==POLICY else ('company','practitioner','qualification_code','verification_reference','valid_from','valid_to')
        if any(str(self.get(k) or '')!=str(value[k]) for k in fields):frappe.throw('医保冻结配置与原始单据范围不一致。')
        if self.doctype==POLICY and self.version_key!=digest([self.family,self.version]):frappe.throw('医保系列版本键不一致。')
        accepted='Published' if self.doctype==POLICY else 'Verified'
        if not old:
            if self.status!='Draft' or self.created_by!=frappe.session.user or self.last_edited_by!=frappe.session.user or self.reviewed_at:frappe.throw('须从未审核的实际登记草稿建立。')
        else:
            mutable={'status','reviewer','submitted_at','reviewed_by','reviewed_at','review_note','withdraw_reason'}
            if old.status=='Draft':mutable|={'content_json','content_digest','source_json','source_digest','title','valid_from','valid_to','review_due_on','verification_reference','last_edited_by'}
            same(self,old,mutable)
            allowed={'Draft':{'Draft','Pending Review'},'Pending Review':{accepted,'Rejected','Withdrawn'},accepted:{'Withdrawn'}}
            if self.status not in allowed.get(old.status,set()):frappe.throw('医保配置状态转换无效。')
        if self.status=='Pending Review':
            if not self.reviewer or self.reviewer in (self.created_by,self.last_edited_by) or not self.submitted_at:frappe.throw('须指定与登记人和最近修改人不同的独立审核人。')
        if self.status in (accepted,'Rejected'):
            if self.reviewed_by!=self.reviewer or self.reviewed_by in (self.created_by,self.last_edited_by) or not self.reviewed_at or not self.review_note:frappe.throw('须由指定独立审核人记录实际审核依据。')
            if not old or old.status!='Pending Review' or self.reviewed_by!=frappe.session.user:frappe.throw('原始审核身份或状态不一致。')
        if self.status=='Withdrawn' and not self.withdraw_reason:frappe.throw('停止后续使用须记录实际依据。')

    def on_trash(self,*args,**kw):frappe.throw('医保版本、核验依据和事件须留存，不能删除、重命名或直接作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
