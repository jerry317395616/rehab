"""No generic document write, share, import, rename or deletion of live evidence."""
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.live_rules import COURSE, GRANT, SEGMENT, EVENT, OPERATION, content, canonical, digest


class LiveDocument(Document):
    def allowed(self):
        if self.docstatus or OPERATION.get() not in ('create', 'edit', 'review', 'state', 'grant', 'ingest', 'event'):
            frappe.throw('直播资料须通过直播中心办理。', frappe.PermissionError)

    before_insert = allowed
    before_validate = allowed

    def validate(self):
        self.allowed()
        old = self.get_doc_before_save()
        if self.doctype == COURSE:
            value = content(self.content_json)
            if self.content_json != canonical(value) or self.content_digest != digest(value):
                frappe.throw('课程介绍摘要不一致。')
            if any(str(self.get(k) or '') != str(value[k]) for k in ('project', 'work', 'title', 'starts_at', 'ends_at', 'audience', 'review_due_on')):
                frappe.throw('课程检索字段与介绍不一致。')
            if self.status in ('Approved','Live','Ended') and (not self.reviewed_at or not self.reviewed_by or self.reviewed_by in (self.created_by,self.last_edited_by)):
                frappe.throw('发布课程须保留独立审核依据。')
            if self.status in ('Live','Ended') and (not self.started_at or not self.started_by):
                frappe.throw('直播须保留实际开启时间与操作人。')
            if self.status == 'Ended' and (not self.ended_at or not self.segment_count):
                frappe.throw('已结束课程须保留实际视频及结束时间。')
        if not old:
            return
        if self.doctype in (SEGMENT, EVENT):
            frappe.throw('直播分片与操作历史不可改写。', frappe.PermissionError)
        if self.doctype == GRANT:
            same(self, old, {'status', 'revoked_by', 'revoked_at', 'revoke_reason'})
            if old.status != 'Active' or self.status != 'Revoked' or OPERATION.get() != 'grant':
                frappe.throw('白名单授权只能撤回，重新授权须建立新记录。')
            return
        editable = {
            'edit': {'title', 'starts_at', 'ends_at', 'audience', 'review_due_on', 'content_json', 'content_digest', 'last_edited_by'},
            'review': {'status', 'reviewer', 'reviewed_by', 'reviewed_at', 'review_note', 'replay_reviewed_by', 'replay_reviewed_at', 'replay_note'},
            'state': {'status', 'started_by', 'started_at', 'ended_by', 'ended_at', 'state_reason'},
            'ingest': {'segment_count', 'total_bytes', 'total_duration', 'discontinuities', 'last_segment_at'},
        }.get(OPERATION.get(), set())
        same(self, old, editable)
        if OPERATION.get() == 'edit' and old.status != 'Draft':
            frappe.throw('送审后的课程介绍不可覆盖，请撤回并另建课程。')

    def on_trash(self, *args, **kwargs):
        frappe.throw('直播课程、分片和权限历史须保留。', frappe.PermissionError)

    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash
    rename = on_trash
