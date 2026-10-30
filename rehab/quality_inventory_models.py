"""Immutable inventory revisions and append-only review events."""
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.quality_inventory_rules import INVENTORY,EVENT,validate
from rehab.screening_rules import canonical,operation

class ReviewInventoryReport(Document):
    pass

class ReviewInventoryDocument(Document):
    def guard(self):
        if self.docstatus or operation()!='quality_inventory':frappe.throw('请通过评审材料工作台操作。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard

    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            if old or self.actor!=frappe.session.user or frappe.db.get_value(INVENTORY,self.inventory,'content_digest')!=self.content_digest:
                frappe.throw('评审清单事件只能由本人追加，且摘要须一致。',frappe.PermissionError)
            return
        try:
            value=json.loads(self.content_json);value=validate(value,self.company)
        except (TypeError,ValueError,KeyError) as exc:frappe.throw(str(exc) or '评审清单无效。')
        rows=[dict(name=r.report,content_digest=r.content_digest,definition_digest=r.definition_digest) for r in self.source_reports]
        if rows!=value['reports'] or canonical(value)!=self.content_json or digest(value)!=self.content_digest:frappe.throw('评审清单、来源报表或摘要不一致。')
        for row in rows:
            source=frappe.db.get_value('Rehab Quality Report',row['name'],['company','content_digest','definition_digest'],as_dict=True)
            if not source or source.company!=self.company or source.content_digest!=row['content_digest'] or source.definition_digest!=row['definition_digest']:frappe.throw('评审清单的来源报表已变化。')
        if old:
            same(self,old,{'source_reports','status','reviewed_by','reviewed_at','review_note'})
            if (old.status,self.status) not in (('Pending Review','Approved'),('Pending Review','Rejected'),('Approved','Withdrawn')):frappe.throw('评审清单状态变更无效。')
        elif self.status!='Pending Review' or self.created_by!=frappe.session.user or self.reviewed_by or self.reviewed_at or self.review_note:
            frappe.throw('评审清单须从本人待审核版本建立。')
        if self.status=='Approved' and (not self.reviewed_by or self.reviewed_by==self.created_by or not self.reviewed_at or not self.review_note):frappe.throw('评审清单须经独立人员审核。')

    def on_trash(self,*args,**kwargs):frappe.throw('评审清单及审核事件不能删除或重命名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
