import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.screening_rules import operation,canonical
from rehab.quality_scale_rules import MAP,EVENT,normalize

class QualityScaleDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='quality-scale':frappe.throw('请通过量表映射工作台操作，审核与来源记录须保留。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            if old or self.actor!=frappe.session.user:frappe.throw('映射事件只能由本人追加。',frappe.PermissionError)
            return
        value=normalize(self.definition_json)
        if 'template_snapshot' not in value or self.template!=value['template']:frappe.throw('须保留完整原生量表版本。')
        if canonical(value)!=self.definition_json or digest(value)!=self.definition_digest or any(str(self.get(k))!=value[k] for k in ('version','valid_from','valid_to')):frappe.throw('映射定义与版本摘要不一致。')
        if old:
            same(self,old,{'status','reviewed_by','reviewed_at','review_note','active_key'})
            if (old.status,self.status) not in (('Pending Review','Approved'),('Pending Review','Rejected'),('Pending Review','Withdrawn'),('Approved','Withdrawn')):frappe.throw('映射版本状态变更无效。')
        elif self.status!='Pending Review' or self.created_by!=frappe.session.user or self.active_key:frappe.throw('映射版本须从本人待审稿建立。')
        if self.status=='Approved' and (not self.reviewed_by or self.reviewed_by==self.created_by or not self.reviewed_at or not self.review_note or self.active_key!=digest([self.company,self.version])):frappe.throw('映射须由独立临床人员核验，版本不得重复。')
    def on_trash(self,*args,**kwargs):frappe.throw('映射版本及审核记录不能删除、重命名或取消。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
