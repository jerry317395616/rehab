import frappe
from frappe.model.document import Document
from rehab.assessment_profile_rules import PROFILE,EVENT,normalize
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.followup_models import same
from rehab.screening_rules import operation


class AssessmentProfileDocument(Document):
    def guard(self,*args,**kwargs):
        if self.docstatus or operation()!='assessment-profile':frappe.throw('评分定义与审核记录仅可通过量表规则工作台操作。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard
    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            if old or self.actor!=frappe.session.user:frappe.throw('评分规则事件只能按本人实际操作追加。',frappe.PermissionError)
            parent=frappe.get_doc(PROFILE,self.profile)
            if self.content_digest!=parent.content_digest:frappe.throw('评分规则事件与原版本不一致。')
            return
        if self.get('source_stamp'):
            from rehab.scale_bank import validate_revision_document
            validate_revision_document(self, old)
            return
        if old and old.get('source_stamp'):
            frappe.throw('量表的修订来源不能移除。', frappe.PermissionError)
        value=normalize(self.content_json)
        if self.content_json!=canonical(value) or self.content_digest!=digest(value) or self.template!=value['base_snapshot']['template'] or self.title!=value['title']:frappe.throw('量表评分定义与其原始版本不一致。')
        if self.version_key!=digest([self.template,self.version]):frappe.throw('量表评分版本键不一致。')
        if old:
            same(self,old,{'status','reviewed_by','reviewed_at','review_note','active_key'})
            if (old.status,self.status) not in {('Pending Review','Published'),('Pending Review','Rejected'),('Pending Review','Withdrawn'),('Published','Superseded'),('Published','Withdrawn'),('Superseded','Withdrawn')}:frappe.throw('评分规则状态变更无效。')
        elif self.status!='Pending Review' or self.created_by!=frappe.session.user or self.active_key:frappe.throw('新评分定义须从本人待审版本建立。')
        if not self.reviewer or self.reviewer==self.created_by:frappe.throw('须指定另一位临床审核人员。')
        if self.status in ('Published','Rejected') and (self.reviewed_by!=self.reviewer or self.reviewed_by==self.created_by or not self.reviewed_at or not self.review_note):frappe.throw('评分规则须由指定独立审核人员核对。')
        if self.status=='Published' and self.active_key!=digest(self.template):frappe.throw('同一原生量表只能有一个当前评分版本。')
        if self.status!='Published' and self.active_key:frappe.throw('非生效评分版本不能占用生效标识。')
    def on_trash(self,*args,**kwargs):frappe.throw('量表评分版本及审核事件须保留，不能删除或改名。',frappe.PermissionError)
    before_cancel=on_trash
    before_discard=on_trash
    before_rename=on_trash
