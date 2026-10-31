import json
import frappe
from frappe.model.document import Document
from frappe.utils import sanitize_html
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.screening_rules import operation,canonical
from rehab.quality_rules import REPORT,EVENT,CHECK,normalize,calculate


class QualityDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='quality':frappe.throw('请通过质控工作台操作，原始口径及审核记录须保留。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==REPORT:
            if not all(self.get(k) for k in ('content_json','content_digest','definition_json','definition_digest','result_json')):frappe.throw('质控原始量、定义、结果和摘要必须完整。')
            definition=json.loads(self.definition_json);value=normalize(self.content_json,definition)
            if self.catalog:
                from rehab.quality_version_rules import CATALOG,period_allowed
                cat=frappe.db.get_value(CATALOG,self.catalog,['company','version','definition_digest'],as_dict=True)
                if not cat or (self.source_dataset and not self.operand_mapping) or cat.company!=self.company or cat.version!=value['catalog_version'] or cat.definition_digest!=digest(definition) or not period_allowed(definition,value['start'],value['end']):
                    frappe.throw('报表与审核指标版本或适用期间不一致。')
            if self.operand_mapping and (not self.source_dataset or not self.catalog):frappe.throw('审核映射须同时绑定冻结数据集和指标版本。')
            if not self.operand_mapping and (self.mapping_json or self.mapping_digest):frappe.throw('没有映射时不能保存映射快照。')
            if self.source_dataset:
                from rehab.quality_data_rules import DATASET,report_content,snapshot_digest
                raw=frappe.db.get_value(DATASET,self.source_dataset,['data_json','refs_json','data_digest'],as_dict=True)
                if not raw:frappe.throw('报表取数数据集不存在。')
                data=json.loads(raw.data_json)
                if self.operand_mapping:
                    from rehab.quality_mapping_rules import MAPPING,mapped_report_content
                    mapping=frappe.db.get_value(MAPPING,self.operand_mapping,['company','catalog','status','mapping_json','mapping_digest'],as_dict=True)
                    if not mapping or mapping.company!=self.company or mapping.catalog!=self.catalog or (not old and mapping.status!='Approved') or not self.mapping_json or self.mapping_json!=mapping.mapping_json or self.mapping_digest!=mapping.mapping_digest or digest(json.loads(self.mapping_json))!=self.mapping_digest:
                        frappe.throw('来源映射未审核、快照不一致或不属于当前指标版本。')
                    if snapshot_digest(data,json.loads(raw.refs_json))!=raw.data_digest:frappe.throw('冻结数据集摘要不一致。')
                    try:expected=mapped_report_content(data,self.source_dataset,raw.data_digest,self.operand_mapping,json.loads(self.mapping_json),self.catalog,definition)
                    except (ValueError,KeyError,TypeError) as exc:frappe.throw(str(exc) or '来源映射无效。')
                    if canonical(value)!=canonical(expected):frappe.throw('映射报表的原始量和来源不能手工覆盖。')
                elif canonical(value)!=canonical(report_content(data,self.source_dataset,raw.data_digest)) or digest(definition)!=digest(data['definition']):frappe.throw('来源绑定报表的原始量、定义或统计口径不能手工覆盖。')
            if canonical(value)!=self.content_json or digest(value)!=self.content_digest:frappe.throw('质控原始数据摘要不一致。')
            if digest(json.loads(self.definition_json))!=self.definition_digest:frappe.throw('质控定义摘要不一致。')
            if digest(json.loads(self.result_json))!=digest(calculate(value,definition)):frappe.throw('质控结果与原始量不一致。')
            # Frappe sanitizes Data after custom validation. Derive the same
            # searchable title before save, retaining original text only in
            # the frozen JSON and rendering it with textContent in our UI.
            if self.title!=sanitize_html(value['title']) or any(str(self.get(k) or '')!=str(value[v] or '') for k,v in (('period_start','start'),('period_end','end'),('catalog_version','catalog_version'))):frappe.throw('质控检索字段不一致。')
            if old:
                submitting=old.status=='Draft' and self.status=='In Review'
                same(self,old,{'title','period_start','period_end','content_json','content_digest','result_json','last_edited_by','status','reviewer','reviewed_by','reviewed_at','review_note','active_key'}|({'review_requested_at','review_cycle'} if submitting else set()))
                if submitting and (not self.review_requested_at or not self.review_cycle or self.review_cycle==old.get('review_cycle')):frappe.throw('每次质控报表送审须记录实际时间和新的送审批次。')
                if old.status not in ('Draft','In Review','Approved'):frappe.throw('质控归档状态不可改写。')
                if old.status!='Draft' and self.content_digest!=old.content_digest:frappe.throw('提交审核后的数据不能改写。')
            elif self.status!='Draft' or self.created_by!=frappe.session.user or self.review_requested_at or self.review_cycle:frappe.throw('质控填报须从本人未送审草稿建立。')
            if self.status=='Approved' and (not self.reviewed_at or not self.reviewed_by or self.reviewed_by in (self.created_by,self.last_edited_by) or not self.review_note):frappe.throw('质控须经独立人员审核。')
        elif old:frappe.throw('质控事件和来源比对只能追加。',frappe.PermissionError)
    def on_trash(self,*args,**kwargs):frappe.throw('质控依据与审核记录须保留，不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
