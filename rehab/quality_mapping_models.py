"""Immutable reviewed mappings; Frappe direct writes are not an approval path."""
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.screening_rules import operation,canonical
from rehab.quality_mapping_rules import MAPPING,EVENT,validate_mapping
from rehab.quality_version_rules import CATALOG
from rehab.quality_data_rules import DATASET,snapshot_digest

class QualityMappingDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='quality_mapping':frappe.throw('请通过质控映射工作台操作。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            if old or self.actor!=frappe.session.user:frappe.throw('映射事件只能由本人追加。',frappe.PermissionError)
            if frappe.db.get_value(MAPPING,self.mapping,'mapping_digest')!=self.mapping_digest:frappe.throw('映射事件摘要不一致。')
            return
        catalog=frappe.db.get_value(CATALOG,self.catalog,['company','definition_json','definition_digest'],as_dict=True)
        dataset=frappe.db.get_value(DATASET,self.reference_dataset,['company','data_json','refs_json','data_digest'],as_dict=True)
        if not catalog or not dataset or catalog.company!=self.company or dataset.company!=self.company:frappe.throw('映射来源和指标版本须属于同一机构。')
        definition=json.loads(catalog.definition_json);data=json.loads(dataset.data_json);refs=json.loads(dataset.refs_json)
        if digest(definition)!=catalog.definition_digest or snapshot_digest(data,refs)!=dataset.data_digest:frappe.throw('映射来源或指标版本摘要不一致。')
        value=json.loads(self.mapping_json)
        try:checked=validate_mapping(value,self.company,self.catalog,definition,data['definition'])
        except (ValueError,KeyError,TypeError) as exc:frappe.throw(str(exc) or '映射来源无效。')
        if canonical(checked)!=self.mapping_json or digest(checked)!=self.mapping_digest or checked['source_definition_digest']!=self.source_definition_digest:
            frappe.throw('映射快照或摘要不一致。')
        if old:
            same(self,old,{'status','reviewed_by','reviewed_at','review_note','active_key'})
            if (old.status,self.status) not in (('Pending Review','Approved'),('Pending Review','Rejected'),('Approved','Withdrawn')):
                frappe.throw('映射状态变更无效。')
        elif self.status!='Pending Review' or self.created_by!=frappe.session.user or self.active_key or self.reviewed_by or self.reviewed_at:
            frappe.throw('映射须从本人待审稿建立。')
        expected=digest([self.company,self.catalog,self.source_definition_digest,data['start'],data['end'],data['mode']]) if self.status=='Approved' else None
        if (self.active_key or None)!=expected:frappe.throw('有效映射键不一致。')
        if self.status=='Approved' and (not self.reviewed_by or self.reviewed_by==self.created_by or not self.reviewed_at or not self.review_note):
            frappe.throw('映射必须由独立临床人员审核。')
    def on_trash(self,*args,**kwargs):frappe.throw('映射及审核事件不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
