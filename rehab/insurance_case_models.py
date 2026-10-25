"""Frozen hospital funding classifications, not insurer approvals or clinical CA."""
import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.followup_models import same
from rehab.insurance_case_rules import SCOPE,CASE,normalize_scope,normalize_case,episode_key,canonical,digest


class ApplicabilityDocument(Document):
    def guard(self,*args,**kw):
        if self.docstatus or operation()!='insurance-applicability':frappe.throw('医保适用范围及资费分类须通过受控审核入口操作。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard

    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype not in (SCOPE,CASE):frappe.throw('医保适用记录类型无效。')
        value=normalize_scope(self.content_json) if self.doctype==SCOPE else normalize_case(self.content_json)
        if self.content_json!=canonical(value) or self.content_digest!=digest(value):frappe.throw('医保适用配置摘要不一致。')
        source=json.loads(self.source_json)
        if self.source_json!=canonical(source) or self.source_digest!=digest(source):frappe.throw('原生适用来源摘要不一致。')
        fields={'company','valid_from','valid_to'}|({'title','review_due_on'} if self.doctype==SCOPE else {'patient','episode_type','episode','mode','jurisdiction','scope','insurance_policy','contract','reference'})
        if any(str(self.get(k) or '')!=str(value[k]) for k in fields):frappe.throw('医保适用记录表头与冻结内容不一致。')
        family=digest([value['company']]) if self.doctype==SCOPE else episode_key(value)
        if self.family!=family or self.version_key!=digest([family,self.version]):frappe.throw('医保适用系列与版本键不一致。')
        accepted='Published' if self.doctype==SCOPE else 'Verified'
        if not old:
            if self.status!='Draft' or self.created_by!=frappe.session.user or self.last_edited_by!=frappe.session.user or self.reviewed_at:frappe.throw('须从实际登记的未审核草稿开始。')
        else:
            mutable={'status','reviewer','submitted_at','reviewed_by','reviewed_at','review_note','withdraw_reason'}
            if old.status=='Draft':mutable|=fields-{'company','patient','episode_type','episode'}|{'content_json','content_digest','source_json','source_digest','last_edited_by'}
            same(self,old,mutable)
            if self.status not in {'Draft':{'Draft','Pending Review'},'Pending Review':{accepted,'Rejected','Withdrawn'},accepted:{'Withdrawn'}}.get(old.status,set()):frappe.throw('医保适用记录状态转换无效。')
        if self.status=='Pending Review' and (not self.reviewer or self.reviewer in (self.created_by,self.last_edited_by) or not self.submitted_at):frappe.throw('须指定另一名独立审核人。')
        if self.status in (accepted,'Rejected'):
            if not old or old.status!='Pending Review' or self.reviewed_by!=self.reviewer or self.reviewed_by!=frappe.session.user or self.reviewed_by in (self.created_by,self.last_edited_by) or not self.review_note or not self.reviewed_at:frappe.throw('须由指定独立审核人记录本次实际依据。')
        if self.status=='Withdrawn' and not self.withdraw_reason:frappe.throw('停止后续使用须记录实际依据。')

    def on_trash(self,*args,**kw):frappe.throw('医保适用分类和核对历史须留存，不能删除或直接改写。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
