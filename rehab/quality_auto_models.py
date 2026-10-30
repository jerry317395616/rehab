import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.screening_rules import operation,canonical
from rehab.quality_auto_rules import SCHEMA

class QualityAutoDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='quality_auto':frappe.throw('自动提取记录只能通过受控后台任务写入。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype=='Rehab Quality Auto Evidence':
            if old:frappe.throw('原文提取记录不可修改。',frappe.PermissionError)
            value=json.loads(self.extraction_json)
            if digest(value)!=self.extraction_digest or canonical(value)!=self.extraction_json:frappe.throw('提取内容摘要不一致。')
        else:
            value=json.loads(self.state_json)
            if value.get('schema')!=SCHEMA or digest(value)!=self.state_digest or canonical(value)!=self.state_json:frappe.throw('自动提取工作清单摘要不一致。')
            sources=('watch_run','regional_watch_run','national_watch_run')
            if sum(bool(self.get(k)) for k in sources)!=1:frappe.throw('必须且只能关联一个公开观察来源。')
            if old and any(old.get(k)!=self.get(k) for k in sources):frappe.throw('不能改变观察来源。',frappe.PermissionError)
    def on_trash(self,*args,**kwargs):frappe.throw('自动提取记录不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
