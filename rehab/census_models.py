import json
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.census_rules import snapshot_digest
from rehab.screening_rules import operation


class CensusDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='census':frappe.throw('请通过全院统计工作台建立和读取统计快照。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        refs=json.loads(self.refs_json or '{}')
        if set(refs) not in ({'rules','admissions','vitals'},{'rules','admissions','vitals','encounters','outpatient_vitals'},{'rules','admissions','vitals','encounters','outpatient_vitals','scope_unavailable'}) or any(not isinstance(v,list) for v in refs.values()):frappe.throw('统计来源清单无效。')
        if old:
            same(self,old,{'status','finished_at','error_note','refs_json','data_json','data_digest','scanned','complete_scope'})
            if old.status!='Queued' or self.status not in ('Completed','Failed'):frappe.throw('统计快照已经冻结。')
        elif self.status!='Queued' or self.actor!=frappe.session.user:frappe.throw('统计请求初始状态无效。')
        if self.status=='Completed':
            data=json.loads(self.data_json)
            if self.data_digest!=snapshot_digest(data['rows'],refs,data['summary']):frappe.throw('统计快照摘要不一致。')
    def on_trash(self,*args,**kwargs):frappe.throw('统计快照须保留追溯，不能删除、重命名或改写。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
