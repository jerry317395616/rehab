"""Route unbooked treatment work and return it when a group is retired."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta

import frappe
from frappe.model.document import Document
from frappe.utils import get_datetime, getdate, now_datetime

from rehab import assignment_api, scheduling_api as scheduling
from rehab.admin_policy import identifier
from rehab.assessment_api import _query_for, _visible_link
from rehab.assessment_rules import validate_note
from rehab.care_catalog import check_version, rule
from rehab.planning_masters import current
from rehab.scheduling_writes import atomic_task_action, controlled_write

ITEM = "Rehab Team Dispatch Item"
TEAM = "Rehab Therapy Team"
OPEN = ("Pending", "Returned")
STATES = (*OPEN, "Dispatched", "Withdrawn")
_action = ContextVar("rehab_team_dispatch_action", default=None)
_source = ContextVar("rehab_team_dispatch_order", default=None)


class TeamDispatchItem(Document):
    def validate(self):
        action = _action.get()
        previous = self.get_doc_before_save()
        valid = (self.is_new() and self.status == "Pending" and action == "Pending") or (
            previous and previous.status in OPEN and action == self.status
            and action in ("Returned", "Dispatched", "Withdrawn")
            and (action != "Returned" or previous.status == "Pending")
            and all(self.get(key) == previous.get(key)
                    for key in ("rehab_order", "company", "department", "patient", "origin_team"))
        )
        if not valid or self.docstatus or self.action_by != frappe.session.user:
            scheduling._deny("待分派记录只能通过受控派工操作。")
        self.open_order = self.rehab_order if self.status in OPEN else None

    def on_trash(self, *args, **kwargs):
        scheduling._deny("待分派记录须保留，请使用撤回操作。")

    before_rename = on_trash
    before_discard = on_trash


def save(item, state, reason):
    item.update(dict(status=state, action_by=frappe.session.user, reason=reason))
    token = _action.set(state)
    try:
        item.save(ignore_permissions=True)
    finally:
        _action.reset(token)


def retirement_pending(team, lock=False):
    rows = frappe.db.sql(
        f"SELECT name FROM `tab{ITEM}` WHERE origin_team=%s AND status='Pending' ORDER BY name"
        + (" FOR UPDATE NOWAIT" if lock else ""),
        (team.name,), pluck=True,
    )
    if rows and not team.team_lead:
        frappe.throw("请先指定组长，再停用治疗组并回收待分派任务。")
    return rows


def return_pending(team):
    rows = retirement_pending(team, lock=True)
    for name in rows:
        item = frappe.get_doc(ITEM, name, for_update=True)
        item.update(dict(returned_to=team.team_lead, returned_at=now_datetime()))
        save(item, "Returned", team.flags.get("dispatch_reason") or "治疗组停用，待分派任务交组长处理。")
    return len(rows)


def open_statuses(orders):
    return {row.open_order: row.status for row in frappe.get_all(ITEM,
        filters={"open_order": ["in", list(orders)]}, fields=["open_order", "status"], limit_page_length=0)} if orders else {}


def assert_no_pending(order, lock=False):
    if frappe.db.get_value(ITEM, {"open_order": order.name}, "status", for_update=lock):
        frappe.throw("该医嘱有待办理的治疗分派，请先在预约工作台完成分派或撤回。")


def same_scope(item, order):
    return (item.patient, item.company, item.department) == (order.patient, order.company, order.clinical_department)


def can_read_source(order):
    return _source.get() == (order.name, order.patient, order.company, order.clinical_department)


@contextmanager
def queue_source(item):
    token = _source.set((item.rehab_order, item.patient, item.company, item.department))
    try:
        yield
    finally:
        _source.reset(token)


def may_handle(item, team):
    if not all(_visible_link(doctype, item.get(field)) for doctype, field in (
        ("Company", "company"), ("Medical Department", "department"), ("Patient", "patient"),
    )):
        return False
    if scheduling._planner():
        return True
    actor = frappe.session.user
    if actor != item.returned_to and (not team.enabled or team.team_lead != actor):
        return False
    from rehab.staff_project_scope import can_use_account, profile
    from rehab.team_mentoring import active_member, is_intern

    if not can_use_account(actor, item.company) or is_intern(actor, profile(item.company, actor)):
        return False
    return actor == item.returned_to or bool(active_member(team, actor, getdate(), getdate()))


def item_order(item, team, lock=False):
    if not may_handle(item, team):
        scheduling._deny("此待分派任务由当前组长或排程人员处理。")
    with queue_source(item):
        order = scheduling._order(item.rehab_order, lock=lock)
    if not same_scope(item, order):
        scheduling._deny("待分派任务与医嘱的患者、科室或机构不一致。")
    return order


def source_available(order):
    from rehab.discharge_status import assert_schedulable
    from rehab.schedule_view_rules import reservation_count

    if order.status not in ("Pending Review", "Awaiting Signature", "Authorized") or (
        order.end_date and getdate(order.end_date) < getdate()
    ):
        frappe.throw("只可分派仍然有效且未关闭的康复医嘱。")
    assert_schedulable(order, lock=True)
    tasks = frappe.get_all("Rehab Treatment Task",
        filters={"rehab_order": order.name, "status": ["in", ["Scheduled", "Accepted", "Completed"]]},
        fields=["name", "status", "therapy_session"], limit_page_length=20001)
    sessions = frappe.get_all("Therapy Session", filters={"rehab_order": order.name, "docstatus": ["!=", 2]},
        fields=["name", "docstatus", "rehab_treatment_task"], limit_page_length=20001)
    if max(len(tasks), len(sessions)) > 20000:
        frappe.throw("医嘱治疗记录过多，请先核对剩余次数。")
    counts = rule(reservation_count, tasks, sessions, order.sessions_planned)
    if counts["remaining"] < 1:
        frappe.throw("医嘱没有剩余可分派的治疗次数。")
    return counts["remaining"]


def active_team(name, order, lock=False):
    team = current(TEAM, rule(identifier, name, "治疗组"), lock=lock)
    if not team.enabled or (team.company, team.department) != (order.company, order.clinical_department):
        frappe.throw("请选择同机构、同科室的启用治疗组。")
    return team


def team_options(order):
    return frappe.get_list(TEAM, filters=dict(enabled=1, company=order.company, department=order.clinical_department),
        fields=["name as value", "team_name as label"], order_by="team_name asc", limit_page_length=0)


def available_people(order, target=None):
    from rehab.staff_project_scope import allowed, can_use_account
    from rehab.team_mentoring import active_member, booking_mentor

    start = max(now_datetime(), get_datetime(order.start_date))
    end = get_datetime(order.end_date) + timedelta(days=1) if order.end_date else None
    shifts = frappe.get_all("Rehab Staff Shift", filters=[
        ["company", "=", order.company], ["department", "=", order.clinical_department],
        ["therapy_type", "=", order.therapy_type], ["enabled", "=", 1], ["ends_at", ">", start],
        ["credential_reference", "is", "set"], ["verified_by", "is", "set"],
        *([["starts_at", "<", end]] if end else []),
    ], fields=["therapist", "company", "starts_at", "ends_at"], order_by="starts_at asc", limit_page_length=1001)
    if len(shifts) > 1000:
        frappe.throw("此项目可用班次过多，请先缩小治疗组范围。")
    if shifts:
        from rehab.roster_absence import effective_shifts
        shifts = effective_shifts(shifts, start, end or max(get_datetime(row.ends_at) for row in shifts))
    names = set()
    for shift in shifts:
        user = shift.therapist
        day = max(getdate(start), getdate(shift.starts_at))
        if user in names or not can_use_account(user, order.company) or (
            target and not active_member(target, user, day, day)
        ):
            continue
        if not all(_visible_link(dt, name, user) for dt, name in (
            ("Patient", order.patient), ("Medical Department", order.clinical_department),
            ("Therapy Type", order.therapy_type),
        )) or not allowed(user, order.company, order.therapy_type):
            continue
        if target and booking_mentor(target, user, order.therapy_type, day, day)[1]:
            continue
        names.add(user)
    if not names:
        return []
    return frappe.get_all("User", filters=dict(name=["in", sorted(names)], enabled=1, user_type="System User"),
        fields=["name as value", "full_name as label"], order_by="full_name asc,name asc", limit_page_length=0)


@frappe.whitelist(methods=["GET"])
def list_items(company=None, patient=None, origin_team=None, rehab_order=None, status="open", page=1, page_size=20):
    from rehab.schedule_workbench_api import access, allowed

    access()
    if not allowed("Rehab Order", {"name", "patient", "patient_name", "therapy_type", "company", "clinical_department"}):
        scheduling._deny("无权读取待分派医嘱字段。")
    if status not in (*STATES, "open", "all"):
        frappe.throw("待分派状态无效。")
    page = scheduling._rule(scheduling.integer, page, "页码")
    page_size = scheduling._rule(scheduling.integer, page_size, "每页条数")
    if not 1 <= page <= 10000 or not 1 <= page_size <= 100:
        frappe.throw("待分派分页范围无效。")
    user = frappe.session.user
    clauses = [f"d.{key} IN ({_query_for(dt, user).replace('%', '%%')})" for key, dt in (
        ("company", "Company"), ("department", "Medical Department"), ("patient", "Patient"),
    )]
    args = []
    for key, value in (("company", company), ("patient", patient), ("origin_team", origin_team), ("rehab_order", rehab_order)):
        if value:
            clauses.append(f"d.{key}=%s")
            args.append(rule(identifier, value, "待分派筛选"))
    if status == "open":
        clauses.append("d.status IN ('Pending','Returned')")
    elif status != "all":
        clauses.append("d.status=%s")
        args.append(status)
    if not scheduling._planner():
        clauses.append("(d.returned_to=%s OR (t.enabled=1 AND t.team_lead=%s))")
        args.extend([user, user])
    rows = frappe.db.sql(
        f"""SELECT d.name FROM `tab{ITEM}` d JOIN `tab{TEAM}` t ON t.name=d.origin_team
        WHERE """ + " AND ".join(clauses) + " ORDER BY d.modified DESC,d.name LIMIT 501",
        tuple(args), pluck=True,
    )
    if len(rows) > 500:
        frappe.throw("待分派记录超过500条，请按机构、治疗组或状态筛选。")
    result = []
    for name in rows:
        item = frappe.get_doc(ITEM, name)
        team = frappe.get_doc(TEAM, item.origin_team)
        try:
            order = item_order(item, team)
        except frappe.PermissionError:
            frappe.clear_messages()
            continue
        from rehab.treatment_workstation_api import staff_name
        result.append(dict(name=item.name, version=str(item.modified), rehab_order=order.name,
            patient_name=order.patient_name, therapy_type=order.therapy_type, status=item.status,
            origin_team=item.origin_team, team_name=team.team_name, returned_at=item.returned_at, reason=item.reason,
            lead_name=staff_name(item.returned_to or team.team_lead) if item.returned_to or team.team_lead else None,
            assigned_name=staff_name(item.assigned_to) if item.assigned_to else None,
            assigned_team_name=frappe.db.get_value(TEAM, item.assigned_team, "team_name") if item.assigned_team else None,
            can_handle=item.status in OPEN, can_withdraw=item.status in OPEN and scheduling._planner()))
    return dict(rows=result[(page-1)*page_size:page*page_size], total=len(result))


@frappe.whitelist(methods=["GET"])
def options(rehab_order=None, name=None, target_team=None, include_people=0):
    scheduling._access()
    if name:
        item = frappe.get_doc(ITEM, rule(identifier, name, "待分派任务"))
        origin = current(TEAM, item.origin_team)
        order = item_order(item, origin)
        if item.status not in OPEN:
            frappe.throw("待分派任务已办结，请刷新。")
    else:
        if not scheduling._planner():
            scheduling._deny()
        order = scheduling._order(rule(identifier, rehab_order, "康复医嘱"), planning=True)
    target = active_team(target_team, order) if target_team else None
    return dict(teams=team_options(order),
        people=available_people(order, target) if name and str(include_people) == "1" else [])


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def enqueue(rehab_order, origin_team):
    scheduling._access()
    if not scheduling._planner():
        scheduling._deny()
    order = scheduling._order(rule(identifier, rehab_order, "康复医嘱"), lock=True, planning=True)
    team = active_team(origin_team, order, lock=True)
    if not team.team_lead:
        frappe.throw("请先为治疗组指定组长。")
    assert_no_pending(order, lock=True)
    routing = assignment_api.history(order)
    if routing and routing[-1].action == "Set":
        frappe.throw("医嘱已有永久派工，请先核对或解除后再加入待分派。")
    source_available(order)
    item = frappe.get_doc(dict(doctype=ITEM, rehab_order=order.name, company=order.company, patient=order.patient,
                               department=order.clinical_department, origin_team=team.name))
    save(item, "Pending", "加入治疗组待分派队列。")
    return dict(name=item.name)


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def resolve(name, expected, action, reason, assigned_to=None, target_team=None):
    scheduling._access()
    if action not in ("dispatch", "withdraw") or (action == "withdraw" and not scheduling._planner()):
        scheduling._deny()
    name = rule(identifier, name, "待分派任务")
    item = frappe.get_doc(ITEM, name)
    origin = current(TEAM, item.origin_team)
    order = item_order(item, origin, lock=True)
    origin = current(TEAM, item.origin_team, lock=True)
    item = frappe.get_doc(ITEM, name, for_update=True)
    if not may_handle(item, origin):
        scheduling._deny("此待分派任务已不由当前人员处理。")
    check_version(item, expected)
    if item.status not in OPEN:
        frappe.throw("待分派任务已办结，请刷新。")
    reason = rule(validate_note, reason, "办理说明", required=True, maximum=1000)
    if action == "withdraw":
        save(item, "Withdrawn", reason)
    else:
        source_available(order)
        assigned = rule(identifier, assigned_to, "接收治疗师")
        target = active_team(target_team, order, lock=True) if target_team else None
        scheduling._therapist(assigned, order)
        if assigned not in {row.value for row in available_people(order, target)}:
            frappe.throw("所选治疗师缺少该项目的核验班次、有效组内关系或项目权限。")
        rows = assignment_api.history(order)
        routing = assignment_api.append(order, "Set", now_datetime().replace(second=0, microsecond=0),
            assignment_api.token(rows), reason, assigned_to=assigned, team_mode="Fixed",
            therapy_team=target.name if target else None)
        item.update(dict(assigned_to=assigned, assigned_team=target.name if target else None,
                         assignment_rule=routing["history"][-1].name))
        save(item, "Dispatched", reason)
    return dict(name=item.name, status=item.status)


@frappe.whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def set_team_enabled(name, expected, enabled):
    from rehab.admin_team_api import read_edit

    if str(enabled) not in ("0", "1"):
        frappe.throw("治疗组启用状态无效。")
    team = read_edit(name, expected)
    enabled = int(enabled)
    if int(team.enabled) != enabled:
        team.enabled = enabled
        team.save()
    return dict(name=team.name, enabled=enabled, returned=team.flags.get("dispatch_returned") or 0)
