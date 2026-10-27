"""Private retained documents with narrow controlled transitions."""
import json
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.consent_rules import TEMPLATE, CASE, SIGNATURE, EVENT, OPERATION, canonical, digest, template_content, capture


class ConsentDocument(Document):
    def allowed(self):
        actions = {TEMPLATE: ('create', 'edit', 'review', 'withdraw'), CASE: ('issue', 'capture', 'withdraw', 'cancel'), SIGNATURE: ('capture',), EVENT: ('event',)}
        if self.docstatus or OPERATION.get() not in actions.get(self.doctype, ()):
            frappe.throw('知情同意及签署记录须通过专用工作台办理。', frappe.PermissionError)

    before_insert = allowed
    before_validate = allowed

    def validate(self):
        self.allowed()
        old = self.get_doc_before_save()
        if self.doctype == TEMPLATE:
            value = template_content(self.content_json)
            if self.content_json != canonical(value) or self.content_digest != digest(value) or self.title != value['title'] or self.purpose != value['purpose']:
                frappe.throw('文书模板内容与摘要不一致。')
            if self.status == 'Published' and (not self.reviewed_at or not self.reviewed_by or self.reviewed_by in (self.created_by, self.last_edited_by)):
                frappe.throw('文书模板须经另一位医院审核人确认。')
        elif self.doctype == CASE:
            if self.snapshot_digest != digest(json.loads(self.snapshot_json)) or self.signature_verified:
                frappe.throw('文书快照不一致或不支持当前验签状态。')
        elif self.doctype == SIGNATURE:
            value = json.loads(self.capture_json)
            if self.capture_digest != digest(value) or canonical(capture(value, self.actor_name)) != self.capture_json or self.signature_verified:
                frappe.throw('签署采集内容不一致或未经CA验证。')
        if not old:
            return
        if self.doctype in (SIGNATURE, EVENT):
            frappe.throw('签署采集及事件历史不可覆盖。', frappe.PermissionError)
        if self.doctype == CASE:
            same(self, old, {'status', 'closed_by', 'closed_at', 'close_reason'})
            if old.status not in ('Open', 'Collected') or self.status not in ('Collected', 'Declined', 'Withdrawn', 'Cancelled'):
                frappe.throw('文书状态不可转换。')
            return
        mutable = {'edit': {'title', 'purpose', 'content_json', 'content_digest', 'last_edited_by'},
                   'review': {'status', 'reviewer', 'reviewed_by', 'reviewed_at', 'review_note'},
                   'withdraw': {'status', 'review_note'}}.get(OPERATION.get(), set())
        same(self, old, mutable)
        if OPERATION.get() == 'edit' and old.status != 'Draft':
            frappe.throw('送审后的正文不能覆盖，请另建模板版本。')

    def on_trash(self, *args, **kwargs):
        frappe.throw('文书、签署采集和事件须保留，不可删除或更名。', frappe.PermissionError)

    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash
    rename = on_trash
