"""Frozen association evidence, with mutable native utilization kept out of its digest."""
import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.followup_models import same
from rehab.insurance_coverage_rules import normalize_link,family,mutation_fields,canonical,digest


class CoverageLinkDocument(Document):
    def guard(self,*args,**kw):
        if self.docstatus or operation()!='insurance-coverage':frappe.throw('项目保障关联须通过受控登记及独立核对入口操作。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard

    def validate(self):
        self.guard();old=self.get_doc_before_save();value=normalize_link(self.content_json);source=json.loads(self.source_json)
        if self.content_json!=canonical(value) or self.content_digest!=digest(value) or self.source_json!=canonical(source) or self.source_digest!=digest(source):frappe.throw('项目保障内容或来源摘要不一致。')
        headers={'company','patient','insurance_case','therapy_type','coverage','billing_uom','currency','valid_from','valid_to','reference'}
        if any(str(self.get(k) or '')!=str(value[k]) for k in headers):frappe.throw('项目保障关联表头与冻结内容不一致。')
        p=source['case'];c=source['coverage'];t=source['therapy']
        if (p['name'],p['company'],p['patient'],c['name'],t['name'])!=(self.insurance_case,self.company,self.patient,self.coverage,self.therapy_type):frappe.throw('项目保障关联与实际来源对象不一致。')
        if self.family!=family(p['family'],self.therapy_type) or self.version_key!=digest([self.family,self.version]):frappe.throw('项目保障关联系列与版本键不一致。')
        if not old:
            if self.status!='Draft' or self.created_by!=frappe.session.user or self.last_edited_by!=frappe.session.user or any(self.get(k) for k in ('reviewer','submitted_at','reviewed_by','reviewed_at','review_note','withdraw_reason')):frappe.throw('须从实际登记且未核对的关联草稿开始。')
        else:
            try:mutable=mutation_fields(old.status,self.status,'Verified',(headers-{'company','patient','therapy_type'})|{'content_json','content_digest','source_json','source_digest','last_edited_by'})
            except ValueError as e:frappe.throw(str(e))
            same(self,old,mutable)
        if self.status=='Pending Review' and (not self.reviewer or self.reviewer in (self.created_by,self.last_edited_by) or not self.submitted_at):frappe.throw('须指定与登记及最近修改人不同的独立核对人。')
        if self.status in ('Verified','Rejected'):
            if not old or old.status!='Pending Review' or self.reviewed_by!=self.reviewer or self.reviewed_by!=frappe.session.user or self.reviewed_by in (self.created_by,self.last_edited_by) or not self.reviewed_at or not self.review_note:frappe.throw('须由指定独立核对人保留实际依据。')
        if self.status=='Withdrawn' and not self.withdraw_reason:frappe.throw('停止项目保障关联须记录实际依据。')

    def on_trash(self,*args,**kw):frappe.throw('项目保障关联及核对历史不能删除、重命名或直接作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
