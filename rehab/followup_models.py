"""Retained follow-up facts. Native document/import APIs cannot create transitions."""
import json
import frappe
from frappe.model.document import Document
from rehab.assessment_rules import digest
from rehab.followup_rules import canonical, normalize, operation, record, record_digest

PREFIX = 'Rehab Followup '
ACTIONS = {
    'Template': {'template_create', 'template_save', 'template_publish', 'template_retire'},
    'Plan': {'plan_create', 'plan_draft', 'plan_activate', 'plan_revision', 'plan_close', 'plan_withdraw'},
    'Revision': {'revision_create'}, 'Event': {'event_create'},
    'Task': {'task_create', 'task_update', 'task_complete', 'task_close', 'task_cancel', 'task_supersede', 'task_reopen'},
    'Record': {'record_create', 'record_save', 'record_submit', 'record_discard'},
}


def deny():
    frappe.throw('随访配置、任务及记录须通过康复随访工作台操作。', frappe.PermissionError)


def same(doc, old, mutable):
    for field in doc.meta.fields:
        key = field.fieldname
        if key not in mutable and str(doc.get(key) or '') != str(old.get(key) or ''):
            frappe.throw('随访原始身份、版本及已归档内容不能改写。', frappe.PermissionError)


class FollowupDocument(Document):
    def before_insert(self):
        if operation() not in ACTIONS.get(self.doctype.removeprefix(PREFIX), set()):
            deny()

    def before_validate(self):
        if operation() not in ACTIONS.get(self.doctype.removeprefix(PREFIX), set()):
            deny()

    def validate(self):
        kind = self.doctype.removeprefix(PREFIX)
        if self.docstatus or operation() not in ACTIONS.get(kind, set()):
            deny()
        old = self.get_doc_before_save()
        if kind in ('Revision', 'Event'):
            if old:
                deny()
            if (self.changed_by if kind == 'Revision' else self.actor) != frappe.session.user:
                deny()
            if kind == 'Revision':
                if self.revision_key != digest([self.followup_plan, self.revision]) or self.policy_digest != digest(json.loads(self.policy_json)):
                    frappe.throw('随访规则版本摘要无效。')
        else:
            getattr(self, '_validate_' + kind.lower())(old)

    def _validate_template(self, old):
        action = operation()
        if self.version_key != digest([self.company, self.family, self.version]):
            frappe.throw('随访模板版本标识无效。')
        rules = normalize(self.rules_json)
        if self.rules_json != canonical(rules) or self.rules_digest != digest(rules):
            frappe.throw('随访模板内容摘要不一致。')
        if not old:
            if action != 'template_create' or self.status != 'Draft' or self.created_by != frappe.session.user:
                deny()
        else:
            if old.status == 'Retired':
                deny()
            mutable = {'title', 'followup_type', 'rules_json', 'rules_digest', 'reference'} if action == 'template_save' else (
                {'status', 'reviewed_by', 'reviewed_at', 'review_note'} if action == 'template_publish' else {'status', 'retired_by', 'retired_at', 'retirement_reason'})
            same(self, old, mutable)
            if action in ('template_save', 'template_publish') and old.status != 'Draft':
                deny()
        expected = {'template_create': 'Draft', 'template_save': 'Draft', 'template_publish': 'Published', 'template_retire': 'Retired'}[action]
        if self.status != expected:
            deny()
        if self.status == 'Published' and (self.reviewed_by != frappe.session.user or not self.reviewed_at or not self.review_note):
            deny()
        if self.status == 'Retired' and (not self.retired_at or not self.retired_by or not self.retirement_reason):
            deny()

    def _validate_plan(self, old):
        action = operation()
        if old:
            if old.status in ('Closed', 'Terminated'):
                deny()
            mutable = {'title', 'starts_on', 'assigned_to', 'assigned_role', 'policy_json', 'policy_digest', 'contact_basis', 'contact_allowed'}
            if action == 'plan_activate':
                mutable |= {'status', 'revision', 'activated_by', 'activated_at', 'activation_note'}
            if action == 'plan_revision':
                mutable |= {'revision'}
            if action in ('plan_close', 'plan_withdraw'):
                mutable = {'status', 'closed_by', 'closed_at', 'close_reason', 'episode_key'}
                if action == 'plan_withdraw':
                    mutable |= {'contact_allowed', 'contact_withdrawn_at'}
            same(self, old, mutable)
            if action in ('plan_draft', 'plan_activate') and old.status != 'Draft':
                deny()
            if action == 'plan_revision' and old.status != 'Active':
                deny()
        elif action != 'plan_create' or self.status != 'Draft' or self.created_by != frappe.session.user:
            deny()
        source = json.loads(self.source_snapshot)
        if self.source_digest != digest(source) or any(str(source.get(k) or '') != str(self.get(k) or '') for k in ('patient', 'patient_name', 'company', 'department', 'inpatient_record', 'admitted_at', 'discharged_at')):
            frappe.throw('出院来源快照不一致。')
        policy = json.loads(self.policy_json)
        if self.policy_digest != digest(policy) or self.policy_json != canonical(policy) or policy['rules'] != normalize(policy['rules']) or str(self.starts_on) != policy['starts_on']:
            frappe.throw('随访计划规则摘要不一致。')
        if self.episode_key != (digest([self.inpatient_record, self.followup_type]) if self.status in ('Draft', 'Active') else None):
            frappe.throw('随访活动计划唯一键无效。')
        if self.status not in ('Draft', 'Active', 'Closed', 'Terminated'):
            deny()
        if self.status in ('Active', 'Closed') and (not self.activated_at or not self.activated_by or not self.contact_basis or not self.contact_allowed or not self.revision):
            frappe.throw('启用随访前须临床确认计划并核实联系依据。')
        if action == 'plan_withdraw' and (self.status != 'Terminated' or self.contact_allowed or not self.contact_withdrawn_at):
            deny()
        if self.status in ('Closed', 'Terminated') and (not self.closed_by or not self.closed_at or not self.close_reason):
            deny()

    def _validate_task(self, old):
        action = operation()
        if old:
            if old.status not in ('Pending', 'Not Completed'):
                deny()
            if old.status == 'Not Completed' and action not in ('task_reopen', 'task_supersede'):
                deny()
            mutable = {'assigned_to', 'assigned_role', 'due_on'} if action == 'task_update' else {'status', 'completed_record', 'closed_reason', 'closed_at'}
            if action == 'task_reopen':
                mutable |= {'assigned_to', 'assigned_role', 'due_on'}
            same(self, old, mutable)
        elif action != 'task_create' or self.status != 'Pending':
            deny()
        snapshot = json.loads(self.task_snapshot)
        node = snapshot['node']
        if self.snapshot_digest != digest(snapshot) or canonical(node['keys']) != self.node_keys or node['due_on'] != str(self.original_due_on) or snapshot['revision'] != self.revision:
            frappe.throw('随访任务节点快照不一致。')
        if self.task_key != digest([self.followup_plan, self.revision, node['keys']]):
            frappe.throw('随访任务唯一标识无效。')
        target = {'task_create': 'Pending', 'task_update': 'Pending', 'task_complete': 'Completed', 'task_close': 'Not Completed', 'task_cancel': 'Cancelled', 'task_supersede': 'Superseded', 'task_reopen': 'Pending'}[action]
        if self.status != target:
            deny()
        if self.status == 'Completed' and not self.completed_record:
            deny()
        if self.status in ('Not Completed', 'Cancelled', 'Superseded') and (not self.closed_reason or not self.closed_at):
            deny()

    def _validate_record(self, old):
        action = operation()
        if old:
            if old.status != 'Draft':
                deny()
            mutable = {'record_json', 'performed_at', 'outcome'} if action == 'record_save' else (
                {'status', 'submitted_at', 'content_digest', 'submit_request_key', 'draft_key'} if action == 'record_submit' else {'status', 'draft_key', 'discard_reason', 'discarded_by', 'discarded_at'})
            same(self, old, mutable)
        elif action != 'record_create' or self.status != 'Draft' or self.recorded_by != frappe.session.user:
            deny()
        snapshot = json.loads(self.task_snapshot)
        payload = record(self.record_json, snapshot['questions'], complete=action == 'record_submit')
        if self.record_json != canonical(payload) or str(self.performed_at or '') != str(payload['performed_at'] or '') or (self.outcome or None) != (payload['outcome'] or None):
            frappe.throw('随访记录内容与原始数据不一致。')
        expected = digest([self.followup_task]) if self.status == 'Draft' else None
        if (self.draft_key or None) != expected or self.signature_status != 'Not Connected':
            frappe.throw('随访草稿标识或签章状态无效。')
        if self.status == 'Submitted' and (not self.submitted_at or not self.submit_request_key or self.content_digest != record_digest(self)):
            frappe.throw('随访归档摘要无效。')
        if self.status == 'Discarded' and (not self.discard_reason or not self.discarded_by or not self.discarded_at):
            deny()

    def on_trash(self, *args, **kwargs):
        frappe.throw('随访配置及事实须保留，不能删除、改名、作废或直接丢弃。', frappe.PermissionError)

    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash

    def rename(self, *args, **kwargs):
        self.on_trash()
