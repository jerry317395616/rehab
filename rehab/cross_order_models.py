import json
import frappe
from frappe.model.document import Document
from rehab.screening_rules import operation
from rehab.followup_models import same
from rehab.cross_order_rules import POLICY,EVENT
from rehab.cross_order_policies import validate_record


class SchedulingLimitDocument(Document):
    def guard(self,*args,**kwargs):
        if self.docstatus or operation()!='scheduling_limit':frappe.throw('跨医嘱规则及审核事件只能通过受控工作台维护。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard

    def validate(self):
        self.guard();old=self.get_doc_before_save()
        if self.doctype==EVENT:
            if old or self.actor!=frappe.session.user or self.action not in ('Created','DraftUpdated','Submitted','Published','Rejected','Withdrawn'):frappe.throw('规则事件只能按真实操作追加。')
            parent=frappe.get_doc(POLICY,self.policy)
            if parent.company!=self.company or parent.content_digest!=self.content_digest or parent.state_digest!=self.state_digest:frappe.throw('规则事件与版本状态不一致。')
            return
        validate_record(self)
        if not self.family or not self.request_key or not self.request_digest:frappe.throw('规则版本缺少服务器身份依据。')
        if not old:
            if self.status!='Draft' or self.created_by!=frappe.session.user or self.last_edited_by!=frappe.session.user or any(self.get(k) for k in ('published_at','reviewed_at','withdrawn_at','reviewer')):frappe.throw('须从真实制定人的未审核草稿开始。')
            if self.base_policy:
                base=frappe.get_doc(POLICY,self.base_policy)
                if base.company!=self.company or base.family!=self.family or base.version>=self.version:frappe.throw('新版本不能改换原机构或系列。')
            elif self.version!=1:frappe.throw('后续版本须保留原版本来源。')
        else:
            transitions={('Draft','Draft'):{'content_json','content_digest','source_json','source_digest','title','valid_from','valid_to','review_due_on','last_edited_by'},
                ('Draft','Pending Review'):{'status','reviewer','submitted_at'},
                ('Pending Review','Published'):{'status','reviewed_by','reviewed_at','review_note','published_at'},
                ('Pending Review','Rejected'):{'status','reviewed_by','reviewed_at','review_note'},
                ('Published','Withdrawn'):{'status','withdrawn_by','withdrawn_at','withdraw_reason'}}
            mutable=transitions.get((old.status,self.status))
            if mutable is None:frappe.throw('跨医嘱规则状态不能直接改写。')
            same(self,old,mutable|{'state_digest'})
        if self.status=='Draft' and self.last_edited_by!=frappe.session.user:frappe.throw('草稿须记录本次实际修改人。')
        if self.status=='Pending Review' and (not self.reviewer or self.reviewer in (self.created_by,self.last_edited_by) or not self.submitted_at):frappe.throw('须指定未参与本版制定的另一名临床审核人。')
        if self.status in ('Published','Rejected') and old and old.status=='Pending Review':
            if self.reviewed_by!=self.reviewer or self.reviewed_by!=frappe.session.user or self.reviewed_by in (self.created_by,self.last_edited_by) or not self.review_note or not self.reviewed_at:frappe.throw('须由指定独立临床审核人记录本次结论。')
        if self.status=='Published' and (not self.published_at or str(self.published_at)!=str(self.reviewed_at)):frappe.throw('规则须保留实际审核发布时间。')
        if self.status=='Withdrawn' and (not self.withdraw_reason or not self.withdrawn_at or self.withdrawn_by!=frappe.session.user):frappe.throw('停止规则须保留实际时间、人员及依据。')

    def on_trash(self,*args,**kwargs):frappe.throw('跨医嘱规则及其审核历史须保留，不能删除、重命名或作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
