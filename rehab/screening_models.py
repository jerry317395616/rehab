import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.screening_rules import RULE, CASE, EVENT, BATCH, operation, normalize, canonical


class ScreeningDocument(Document):
    def guard(self):
        if self.docstatus or operation() not in {RULE:('create','edit','transition'),CASE:('screen','rematch','review','assign'),EVENT:('event',),BATCH:('batch',)}.get(self.doctype,()):
            frappe.throw('请通过早期康复筛查工作台操作，原始依据须保留。',frappe.PermissionError)

    before_insert = guard
    before_validate = guard

    def validate(self):
        self.guard(); old = self.get_doc_before_save()
        if self.doctype == RULE:
            value = normalize(self.content_json)
            if canonical(value) != self.content_json or digest(value) != self.content_digest or value['title'] != self.title or value['recipient'] != self.recipient:
                frappe.throw('筛查规则摘要或索引字段不一致。')
            if self.version_key != digest([self.company,self.family,self.version]):frappe.throw('规则版本不一致。')
            if old:
                mutable = {'title','recipient','content_json','content_digest','last_edited_by'} if operation()=='edit' else {'status','reviewer','reviewed_by','reviewed_at','review_note','active_key','scan_cursor'}
                same(self,old,mutable)
                if operation()=='edit' and old.status!='Draft':frappe.throw('仅草稿可以编辑。')
            elif operation()!='create' or self.status!='Draft' or self.created_by!=frappe.session.user:frappe.throw('新规则须从本人草稿开始。')
            if self.status in ('Published','Scheduled') and (not self.reviewed_by or self.reviewed_by in (self.created_by,self.last_edited_by) or not self.review_note or not self.reviewed_at):frappe.throw('规则须经过独立临床审核。')
            if (self.active_key or None)!=(digest([self.company,self.family]) if self.status=='Published' else None):frappe.throw('规则发布键不一致。')
        elif self.doctype==CASE:
            if old:
                same(self,old,{'status','reviewed_by','reviewed_at','review_note','review_digest','batch'} if operation() in ('review','assign') else {'status'} if operation()=='rematch' else set())
                if operation()=='rematch' and (old.status not in ('Confirmed','Dismissed') or self.status!='New'):
                    frappe.throw('仅已复核且尚未分派的筛查可以重新进入待复核。')
            elif operation()!='screen' or self.status!='New':frappe.throw('筛查记录须来自实际匹配。')
        elif self.doctype==BATCH:
            if old:
                same(self,old,{'status','tasks_json'})
                if old.status!='Building' or self.status!='Applied':frappe.throw('分派批次不能重复改写。')
            elif self.status!='Building':frappe.throw('分派批次初始状态无效。')
        else:
            if old:frappe.throw('筛查事件只能追加。')
            if self.source_json:
                source=json.loads(self.source_json)
                if not self.screening_case or digest(source)!=self.source_digest or (source.get('vital') or {}).get('name')!=(self.source_vital or None):frappe.throw('筛查输入快照与来源摘要不一致。')

    def on_trash(self,*args,**kwargs):
        frappe.throw('筛查规则、记录及事件须保留，请使用工作台撤回。',frappe.PermissionError)

    before_cancel = on_trash
    before_rename = on_trash
    before_discard = on_trash
    rename = on_trash
