import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.screening_rules import operation
from rehab.quality_version_rules import CATALOG, EVENT

class QualityVersionDocument(Document):
    def guard(self):
        if self.docstatus or operation() != 'quality_version': frappe.throw('请通过质控版本工作台操作。', frappe.PermissionError)
    before_insert = guard
    before_validate = guard
    def validate(self):
        self.guard(); old=self.get_doc_before_save()
        if self.doctype == EVENT:
            if old or self.actor != frappe.session.user: frappe.throw('版本事件只能由本人追加。', frappe.PermissionError)
            return
        definition=json.loads(self.definition_json)
        if digest(definition)!=self.definition_digest or any(str(self.get(k))!=str(definition[k]) for k in ('version','valid_from','valid_to')):
            frappe.throw('版本定义、日期或摘要不一致。')
        if definition['source_candidate']!=self.candidate: frappe.throw('版本来源不一致。')
        if old:
            same(self,old,{'status','reviewed_by','reviewed_at','review_note','active_key'})
            if (old.status,self.status) not in (('Pending Review','Approved'),('Pending Review','Rejected'),('Approved','Withdrawn')):
                frappe.throw('指标版本状态变更无效。')
        elif self.status!='Pending Review' or self.created_by!=frappe.session.user or self.active_key:
            frappe.throw('指标版本须从本人待审稿建立。')
        if self.status=='Approved' and (not self.reviewed_by or self.reviewed_by==self.created_by or not self.reviewed_at or self.active_key!=digest([self.company,self.version])):
            frappe.throw('指标版本必须独立审核且版本编号唯一。')
    def on_trash(self,*args,**kwargs): frappe.throw('指标版本及事件不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
