"""Library publication and patient-specific application receipts are retained."""
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_models import same
from rehab.protocol_rules import PROTOCOL, USE, EVENT, operation, normalize, canonical


class ProtocolDocument(Document):
    def allowed(self):
        actions = {PROTOCOL: ('create', 'edit', 'transition'), USE: ('apply',), EVENT: ('event',)}
        if self.docstatus or operation() not in actions.get(self.doctype, ()):
            frappe.throw('方案、合并医嘱及分派记录须通过方案工作台操作。', frappe.PermissionError)

    def before_insert(self):
        self.allowed()

    def before_validate(self):
        self.allowed()

    def validate(self):
        self.allowed(); old = self.get_doc_before_save()
        if self.doctype == PROTOCOL:
            value = normalize(self.content_json)
            if self.content_json != canonical(value) or self.content_digest != digest(value):
                frappe.throw('方案内容摘要不一致。')
            if any(str(self.get(k) or '') != str(value[k]) for k in ('title', 'kind', 'category', 'impairment', 'review_due_on')):
                frappe.throw('方案检索字段与内容不一致。')
            if self.version_key != digest([self.company, self.family, self.version]):
                frappe.throw('方案版本摘要不一致。')
            if old:
                mutable = {'title', 'kind', 'category', 'impairment', 'review_due_on', 'content_json', 'content_digest', 'last_edited_by'} if operation() == 'edit' else {
                    'status', 'reviewer', 'reviewed_by', 'reviewed_at', 'review_note', 'active_key'}
                same(self, old, mutable)
                if operation() == 'edit' and old.status != 'Draft':
                    frappe.throw('只有草稿可编辑。')
            elif operation() != 'create' or self.status != 'Draft' or self.created_by != frappe.session.user:
                frappe.throw('新方案必须从本人草稿建立。')
            if self.status == 'Published' and (not self.reviewed_by or self.reviewed_by in (self.created_by, self.last_edited_by) or not self.reviewed_at or not self.review_note):
                frappe.throw('方案须经不同于作者和编辑人的临床审核人发布。')
            if (self.active_key or None) != (digest([self.company, self.family]) if self.status == 'Published' else None):
                frappe.throw('当前发布版本唯一键不一致。')
        elif self.doctype == USE:
            if old:
                same(self, old, {'status', 'result_json'})
                if old.status != 'Building' or self.status != 'Applied':
                    frappe.throw('已完成分派记录不能改写。')
            elif self.status != 'Building' or self.actor != frappe.session.user:
                frappe.throw('分派记录建立无效。')
            if self.status == 'Applied' and not json.loads(self.result_json):
                frappe.throw('分派结果不能为空。')
        elif old or self.actor != frappe.session.user:
            frappe.throw('方案事件只能追加。', frappe.PermissionError)

    def on_trash(self, *args, **kwargs):
        frappe.throw('方案和分派依据须保留，请使用工作台删除或撤回操作。', frappe.PermissionError)

    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash
    rename = on_trash
