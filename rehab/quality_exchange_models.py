"""Immutable format, audit events and frozen generated exchange packages."""
import base64
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.quality_exchange_rules import PROFILE,EVENT,PACKAGE,render,validate
from rehab.screening_rules import canonical,operation

def report_snapshot(doc):
    fields=('name','company','department','catalog_version','catalog','source_dataset','operand_mapping','content_digest','definition_digest','mapping_digest','created_by','reviewed_by','status')
    result={key:doc.get(key) for key in fields}
    result.update(period_start=str(doc.period_start),period_end=str(doc.period_end),reviewed_at=str(doc.reviewed_at or ''),
                  content=json.loads(doc.content_json),definition=json.loads(doc.definition_json),metrics=json.loads(doc.result_json))
    return result

def package_value(format_doc,report_doc):
    profile=json.loads(format_doc.format_json);reference=frappe.get_doc('Rehab Quality Report',format_doc.reference_report)
    if digest(profile)!=format_doc.format_digest:raise ValueError('交换格式摘要不一致。')
    definition=json.loads(reference.definition_json);snapshot=report_snapshot(report_doc)
    raw,manifest=render(profile,format_doc.company,format_doc.reference_report,definition,snapshot)
    return dict(schema='rehab-quality-exchange-package-v1',format=profile,report=snapshot,
                csv_base64=base64.b64encode(raw).decode('ascii'),manifest=manifest)

class ExchangeDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='quality_exchange':frappe.throw('请通过质控交换工作台操作。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            if old or self.actor!=frappe.session.user:frappe.throw('交换事件只能由本人追加。',frappe.PermissionError)
            if frappe.db.get_value(PROFILE,self.format,'format_digest')!=self.format_digest:frappe.throw('交换事件的格式摘要不一致。')
            if self.package:
                package=frappe.db.get_value(PACKAGE,self.package,['data_digest','format'],as_dict=True)
                if not package or package.format!=self.format or package.data_digest!=self.package_digest:frappe.throw('交换事件的数据摘要或格式不一致。')
            return
        if self.doctype==PACKAGE:
            if old or self.created_by!=frappe.session.user:frappe.throw('生成的交换内容不能改写。',frappe.PermissionError)
            format_doc=frappe.get_doc(PROFILE,self.format);report=frappe.get_doc('Rehab Quality Report',self.report)
            if format_doc.status!='Approved' or format_doc.company!=self.company or report.company!=self.company or self.format_digest!=format_doc.format_digest or self.report_digest!=report.content_digest:
                frappe.throw('交换格式或来源报表不一致。')
            try:value=package_value(format_doc,report)
            except (ValueError,KeyError,TypeError) as exc:frappe.throw(str(exc) or '交换内容无效。')
            if canonical(value)!=self.data_json or digest(value)!=self.data_digest:frappe.throw('交换内容及摘要不一致。')
            return
        reference=frappe.db.get_value('Rehab Quality Report',self.reference_report,['company','definition_json','definition_digest'],as_dict=True)
        if not reference or reference.company!=self.company:frappe.throw('参考报表不属于该机构。')
        try:
            definition=json.loads(reference.definition_json);value=json.loads(self.format_json)
            checked=validate(value,self.company,self.reference_report,definition)
        except (ValueError,KeyError,TypeError) as exc:frappe.throw(str(exc) or '交换格式无效。')
        if digest(definition)!=reference.definition_digest or self.definition_digest!=reference.definition_digest or canonical(checked)!=self.format_json or digest(checked)!=self.format_digest:
            frappe.throw('交换格式或指标定义摘要不一致。')
        if old:
            same(self,old,{'status','reviewed_by','reviewed_at','review_note','active_key'})
            if (old.status,self.status) not in (('Pending Review','Approved'),('Pending Review','Rejected'),('Approved','Withdrawn')):frappe.throw('交换格式状态变更无效。')
        elif self.status!='Pending Review' or self.created_by!=frappe.session.user or self.active_key or self.reviewed_by or self.reviewed_at:
            frappe.throw('交换格式须从本人待审稿建立。')
        expected=digest([self.company,value['destination'],value['title'],self.definition_digest]) if self.status=='Approved' else None
        if (self.active_key or None)!=expected:frappe.throw('交换格式有效键不一致。')
        if self.status=='Approved' and (not self.reviewed_by or self.reviewed_by==self.created_by or not self.reviewed_at or not self.review_note):frappe.throw('交换格式须由独立临床人员审核。')
    def on_trash(self,*args,**kwargs):frappe.throw('交换格式、数据和事件不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
