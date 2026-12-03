"""Append-only defaults for future treatment bookings, serialized by the order lock."""
from rehab.function_access import business_whitelist
from contextvars import ContextVar
import frappe
from frappe.model.document import Document
from frappe.utils import get_datetime, now_datetime
from rehab.assessment_rules import digest
from rehab.assignment_rules import matches, selected
from rehab.scheduling_writes import atomic_task_action, controlled_write

RULE = 'Rehab Assignment Rule'
FIELDS = ('name', 'rehab_order', 'revision', 'action', 'effective_from', 'assigned_to', 'team_mode',
          'therapy_team', 'source_task', 'actor', 'event_time', 'reason', 'previous_rule', 'content_digest')
_writing = ContextVar('rehab_assignment_write', default=None)


def fingerprint(value):
    return digest({k: str(value.get(k) or '') for k in FIELDS if k not in ('name', 'content_digest')})


class AssignmentRule(Document):
    def validate(self):
        if not self.is_new() or _writing.get() != fingerprint(self) or self.content_digest != fingerprint(self):
            frappe.throw('永久派工规则只能通过受控转派追加，不能改写历史。', frappe.PermissionError)
        if self.docstatus or self.actor != frappe.session.user:
            frappe.throw('派工规则作者或状态无效。', frappe.PermissionError)

    def before_rename(self, *args, **kwargs):
        frappe.throw('永久派工历史不能重命名或删除。', frappe.PermissionError)

    def rename(self, *args, **kwargs):
        self.before_rename()

    def on_trash(self):
        self.before_rename()

    def before_discard(self):
        self.before_rename()


def history(order, lock=False):
    if lock:
        # A normal read can retain a snapshot from before the order lock.
        rows = frappe.db.sql("select " + ",".join(FIELDS) + " from `tab" + RULE
            + "` where rehab_order=%s order by revision asc limit 1001 for update", order.name, as_dict=True)
    else:
        rows = frappe.get_all(RULE, filters={'rehab_order': order.name}, fields=list(FIELDS),
            order_by='revision asc', limit_page_length=1001)
    if len(rows) > 1000:
        frappe.throw('该医嘱派工历史过多，请联系康复管理员核对。')
    previous = None
    for index, row in enumerate(rows, 1):
        if row.revision != index or (row.previous_rule or None) != previous or fingerprint(row) != row.content_digest:
            frappe.throw('永久派工历史不完整或摘要不一致，请联系康复管理员。')
        previous = row.name
    return rows


def token(rows):
    return digest([r.name for r in rows])


def check_token(rows, expected):
    if not expected or token(rows) != expected:
        frappe.throw('永久派工规则已变化，请重新读取后操作。', frappe.TimestampMismatchError)


def context(order, lock=False):
    rows = history(order, lock)
    return dict(token=token(rows), history=rows, current=selected(rows, now_datetime()))


def assert_assignment(order, assigned_to, therapy_team, starts_at, lock=False):
    from rehab.team_dispatch import assert_no_pending
    assert_no_pending(order, lock)
    if not matches(history(order, lock), assigned_to, therapy_team, starts_at):
        frappe.throw('该时段已有永久派工规则，请沿用指定治疗师及治疗组，或先调整、解除永久派工。')


def append(order, action, effective_from, expected, reason, assigned_to=None,
           team_mode='Keep', therapy_team=None, source_task=None):
    # All callers must lock the clinical order first. The rule stores no clinical authorization.
    rows = history(order, lock=True)
    check_token(rows, expected)
    if action == 'Set' and assigned_to:
        if source_task:
            from rehab.team_dispatch import assert_no_pending
            assert_no_pending(order, lock=True)
        from rehab.staff_project_scope import assert_allowed
        from rehab.treatment_execution_role import require
        assert_allowed(assigned_to, order.company, order.therapy_type, lock=True)
        require(order, assigned_to)
    value = dict(doctype=RULE, rehab_order=order.name, revision=len(rows) + 1, action=action,
        effective_from=get_datetime(effective_from), assigned_to=assigned_to, team_mode=team_mode,
        therapy_team=therapy_team, source_task=source_task, actor=frappe.session.user,
        event_time=now_datetime(), reason=reason, previous_rule=rows[-1].name if rows else None)
    value['content_digest'] = fingerprint(value)
    key = _writing.set(value['content_digest'])
    try:
        frappe.get_doc(value).insert(ignore_permissions=True)
    finally:
        _writing.reset(key)
    return context(order, lock=True)


@business_whitelist(methods=['POST'])
@atomic_task_action
@controlled_write
def clear(rehab_order, expected_assignment_token, reason, preview_token=None):
    from rehab.dispatch_console import legacy_change
    return legacy_change(preview_token,dict(name=rehab_order,action="clear",assignment_token=expected_assignment_token,reason=reason))
