"""Date-specific team projections. Never grant access to source records or create appointments."""

from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate, get_datetime, now_datetime
from rehab import charge_access as A, roster_api as R, roster_board as B, roster_console as C
from rehab import team_console as teams, team_mentoring as mentoring
from rehab import staff_project_scope as S
from rehab.admin_qualification import assert_current
from rehab.function_access import business_whitelist
from rehab.roster_permissions import roster_department_scope
from rehab.roster_rules import day
from rehab.treatment_execution_role import matches, project_role


def readable(kind, fields):
    return A.can(kind, "read") and set(fields) <= set(A.fields(kind, fields))


def dispatch_counts(doc):
    kind = "Rehab Team Dispatch Item"
    if not readable(kind, ["company", "department", "origin_team", "status"]):
        return None
    return len(
        A.query(
            kind,
            fields=["name"],
            filters=dict(
                company=doc.company,
                department=doc.department,
                origin_team=doc.name,
                status=["in", ["Pending", "Returned"]],
            ),
            limit=None,
        )
    )


def schedule(doc, first, people):
    if not A.can(R.SLOT, "read") or not A.can(R.PLAN, "read"):
        return None
    try:
        board = B.week(doc.company, doc.department, str(first))
    except frappe.PermissionError:
        return None
    rows = [r for r in board["rows"] if r["therapist"] in people and r["enabled"]]
    verified = defaultdict(list)
    if rows:
        for shift in frappe.get_all(
            R.SHIFT,
            fields=["roster_slot", "therapy_type", "therapist", "starts_at", "ends_at"],
            filters={
                "company": doc.company,
                "department": doc.department,
                "roster_slot": ["in", [r["name"] for r in rows]],
                "enabled": 1,
                "verified_by": ["is", "set"],
                "credential_reference": ["is", "set"],
            },
        ):
            verified[shift.roster_slot].append(shift)
    result = []
    for row in rows:
        user = row["therapist"]
        d = getdate(row["work_date"])
        if not mentoring.active_member(doc, user, d, d):
            continue
        windows = [
            (get_datetime(item["starts_at"]), get_datetime(item["ends_at"]))
            for item in row["available_periods"]
        ]
        ids = {v["value"] for v in row["projects"]}
        projects = sorted(
            {
                v.therapy_type
                for v in verified[row["name"]]
                if v.therapist == user
                and v.therapy_type in ids
                and any(
                    a < get_datetime(v.ends_at) and b > get_datetime(v.starts_at)
                    for a, b in windows
                )
            }
        )
        result.append(
            dict(
                therapist=user,
                date=str(d),
                kind=row["work_kind"],
                starts_at=row["starts_at"],
                ends_at=row["ends_at"],
                available=row["available_minutes"],
                used=row["minutes"],
                booked=row["booked"],
                projects=projects,
                affected=bool(row["hr_impacts"]),
            )
        )
    return result


def qualify(doc, user, project, at, role, usable):
    if not doc.enabled:
        return "治疗组已停用"
    if not usable:
        return "人员账号或科室授权不适用"
    if not matches(user, role):
        return "执行岗位不符"
    if not C._visible_link("Therapy Type", project, user):
        return "人员无项目读取权限"
    messages = list(frappe.local.message_log or [])
    try:
        assert_current(user, doc.company, doc.department, project, at, at + timedelta(minutes=1))
        if mentoring.booking_mentor(doc, user, project, at, at)[1]:
            return "缺少有效带教或老师项目资格"
    except frappe.ValidationError, frappe.PermissionError:
        return "项目对照、带教范围或资质不符"
    finally:
        frappe.local.message_log = messages
    return ""


@business_whitelist(methods=["GET"])
@roster_department_scope
def overview(name, date):
    teams.access()
    doc = teams.checked(name)
    try:
        chosen = day(date)
    except ValueError as exc:
        A.fail(str(exc))
    first = chosen - timedelta(days=chosen.weekday())
    result = teams.present(doc, True)
    labels = teams.member_names(doc)
    staff = {m.therapist for m in doc.members if m.therapist in labels}
    slots = schedule(doc, first, staff)
    active = {u: mentoring.active_member(doc, u, chosen, chosen) for u in staff}
    active = {u: m for u, m in active.items() if m}
    stats = {}
    alerts = []
    for u, m in active.items():
        duty = [r for r in slots or [] if r["therapist"] == u and r["date"] == str(chosen)]
        available = sum(r["available"] for r in duty) if slots is not None else None
        if m.valid_to and 0 <= (getdate(m.valid_to) - chosen).days <= 7:
            alerts.append(f"{labels[u]} 将于 {m.valid_to} 结束在组")
        if mentoring.is_intern(u, S.profile(doc.company, u)) and not mentoring.assigned_teacher(
            doc, u, chosen, chosen
        ):
            alerts.append(f"{labels[u]} 缺少有效的组内带教老师")
        stats[u] = dict(
            available=available,
            used=sum(r["used"] or 0 for r in duty),
            on_duty=bool(available),
            booked=0,
            pending=0,
        )
    if doc.enabled and doc.team_lead not in active:
        alerts.append("当天没有可见的在组组长，请核对成员有效期和权限")
    task_fields = ["company", "department", "assigned_to", "status", "starts_at", "ends_at"]
    load = readable(B.TASK, task_fields)
    if load and active:
        for task in A.query(
            B.TASK,
            fields=["assigned_to", "status"],
            filters=dict(
                company=doc.company,
                department=doc.department,
                assigned_to=["in", list(active)],
                status=["in", ["Scheduled", "Accepted", "Completed"]],
                starts_at=[
                    "between",
                    [str(chosen) + " 00:00:00", str(chosen) + " 23:59:59.999999"],
                ],
            ),
            limit=None,
        ):
            stats[task.assigned_to]["booked"] += 1
            stats[task.assigned_to]["pending"] += int(task.status != "Completed")
    for u in active:
        if not load:
            stats[u].update(used=None, booked=None, pending=None)
        if slots is None:
            stats[u]["used"] = None
    projects = None
    if not result["hidden_links"] and A.can("Therapy Type", "read"):
        projects = []
        catalog = B.catalog(doc.company, doc.department)
        usable = {u: C.eligible(u, doc.company, doc.department) for u in active}
        at = now_datetime() if chosen == getdate() else get_datetime(f"{chosen} 12:00:00")
        for key, label in catalog.items():
            role = project_role(key)
            people = []
            for u in sorted(active):
                why = qualify(doc, u, key, at, role, usable[u])
                scheduled = (
                    None
                    if slots is None
                    else any(
                        row["date"] == date and row["therapist"] == u and key in row["projects"]
                        for row in slots
                    )
                )
                people.append(dict(therapist=u, person=labels[u], reason=why, scheduled=scheduled))
            projects.append(dict(value=key, label=label, people=people))
    return A.no_store(
        dict(
            team=result,
            first=str(first),
            date=str(chosen),
            stats=stats,
            slots=slots,
            projects=projects,
            alerts=alerts,
            pending=dispatch_counts(doc),
            can_load=load,
        )
    )
