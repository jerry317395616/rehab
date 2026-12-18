"""Preview and apply team changes under native document locks. Membership dates are inclusive."""

import hashlib
import json
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, getdate, now_datetime
from rehab import charge_access as A, team_console as C, team_catalog as T, team_workspace as W
from rehab import team_mentoring as M, roster_api as R
from rehab.assignment_rules import selected
from rehab.roster_rules import day

KEYS = (
    "name",
    "modified",
    "team_name",
    "company",
    "department",
    "team_lead",
    "enabled",
    "notes",
    "members",
    "reason",
    "move",
    "review",
)


def assignments(doc, cutoff):
    if not cutoff:
        return 0
    if not W.readable(
        "Rehab Assignment Rule",
        ["assigned_to", "therapy_team", "effective_from", "action", "rehab_order"],
    ) or not W.readable("Rehab Order", ["company", "clinical_department", "status", "end_date"]):
        return None
    from rehab.assignment_api import history
    from rehab import dispatch_console as dispatch
    # Assignment history is read through authorized orders, as in dispatch_console.
    # A department lead does not have general User link read permission.

    ids = {
        x.rehab_order
        for x in frappe.get_all(
            "Rehab Assignment Rule",
            fields=["rehab_order"],
            filters={"therapy_team": doc.name, "assigned_to": ["in", list(cutoff)]},
            limit=None,
        )
    }
    if not ids:
        return 0
    # Include hidden references in the blocking guard but never expose their count.
    orders = frappe.get_all(
        "Rehab Order",
        fields=["name", "end_date"],
        filters={
            "name": ["in", list(ids)],
            "company": doc.company,
            "clinical_department": doc.department,
            "status": ["in", ["Pending Review", "Awaiting Signature", "Authorized"]],
        },
        limit=None,
    )
    count = 0
    for order in orders:
        rules = history(order)
        dates = {max(now_datetime(), get_datetime(d)) for d in cutoff.values()}
        dates.update(
            get_datetime(r.effective_from)
            for r in rules
            if get_datetime(r.effective_from) >= now_datetime()
        )
        for when in dates:
            if order.end_date and getdate(order.end_date) < when.date():
                continue
            rule = selected(rules, when)
            if (
                rule
                and rule.therapy_team == doc.name
                and rule.assigned_to in cutoff
                and when.date() >= cutoff[rule.assigned_to]
            ):
                messages = list(frappe.local.message_log or [])
                try:
                    dispatch.order(order.name)
                except frappe.PermissionError:
                    return None
                finally:
                    frappe.local.message_log = messages
                count += 1
                break
    return count


def impact(old, doc):
    info = dict(tasks=0, bookings=0, slots=0, mentoring=0, assignments=0, dispatch=0, changed=0)
    if not old:
        info["changed"] = len(doc.members)
        return info
    previous = {r.name: r for r in old.members}
    cutoff = {}
    impacted = set()
    for row in doc.members:
        before = previous.get(row.name)
        if not before:
            info["changed"] += 1
            continue
        if before.valid_to and getdate(before.valid_to) < getdate():
            continue
        if old.enabled and not doc.enabled:
            cutoff[row.therapist] = getdate()
        elif row.valid_to and (
            not before.valid_to or getdate(row.valid_to) < getdate(before.valid_to)
        ):
            cutoff[row.therapist] = getdate(row.valid_to) + timedelta(days=1)
        if (
            row.therapist in cutoff
            or row.member_role != before.member_role
            or (row.mentor or "") != (before.mentor or "")
        ):
            impacted.add(row.therapist)
            info["changed"] += 1
    for student in old.members:
        if (
            student.mentor
            and (student.mentor in impacted or student.therapist in impacted)
            and (not student.valid_to or getdate(student.valid_to) >= getdate())
        ):
            info["mentoring"] += 1
            impacted.add(student.therapist)
    info["dispatch"] = W.dispatch_counts(old)
    info["assignments"] = assignments(old, cutoff)
    if not impacted:
        return info
    scope = dict(company=old.company, department=old.department)
    if W.readable(
        W.B.TASK,
        ["company", "department", "assigned_to", "therapy_team", "status", "starts_at", "ends_at"],
    ):
        tasks = A.query(
            W.B.TASK,
            fields=["starts_at", "ends_at", "assigned_to"],
            filters=dict(
                **scope,
                therapy_team=old.name,
                assigned_to=["in", list(impacted)],
                status=["in", ["Scheduled", "Accepted"]],
            ),
            limit=None,
        )
        info["tasks"] = len(tasks)
        info["bookings"] = sum(get_datetime(r.starts_at) > now_datetime() for r in tasks)
    else:
        info.update(tasks=None, bookings=None)
    if W.readable(R.SLOT, ["company", "department", "enabled", "therapist", "starts_at"]):
        info["slots"] = len(
            A.query(
                R.SLOT,
                fields=["name"],
                filters=dict(
                    **scope,
                    therapist=["in", list(impacted)],
                    enabled=1,
                    starts_at=[">", now_datetime()],
                ),
                limit=None,
            )
        )
    else:
        info["slots"] = None
    return info


def validate(doc):
    # Use the same native guard before presenting the preview and inside doc.save().
    if not doc.is_new():
        doc.load_doc_before_save()
    T.validate_master(doc)
    for student in doc.members:
        if not student.mentor or student.valid_to and getdate(student.valid_to) < getdate():
            continue
        start = max(getdate(), getdate(student.valid_from))
        mentor = M.active_member(doc, student.mentor, start, start)
        if (
            mentor
            and mentor.valid_to
            and (not student.valid_to or getdate(student.valid_to) > getdate(mentor.valid_to))
        ):
            A.fail("带教老师的在组期限未覆盖实习成员，请先调整带教关系或结束日期。")


def process(data, confirm):
    C.access(write=True)
    values = A.payload(data, KEYS)
    reason = C.note(values.get("reason"), "变更说明", True)
    source = values.get("name")
    move = (
        A.payload(values["move"], ("name", "modified", "row", "mentor"))
        if values.get("move")
        else None
    )
    if move and (not source or not move.get("name") or move["name"] == source):
        A.fail("请选择不同的目标治疗组。")
    dest = None
    old = None
    if source:
        names = [A.text(source)]
        if move:
            names.append(A.text(move["name"]))
        docs = {k: C.checked(k, "write", True) for k in sorted(names)}
        for record in docs.values():
            if C.present(record)["hidden_links"]:
                A.fail("存在无权查看的人员，不能变更。", frappe.PermissionError)
        doc = docs[source]
        A.version(doc, values.get("modified"))
        old = frappe.get_doc(T.TEAM, source, for_update=True)
        if move:
            dest = docs[move["name"]]
            A.version(dest, move.get("modified"))
            if not dest.enabled or (dest.company, dest.department) != (doc.company, doc.department):
                A.fail("转组仅可选择同机构、同科室的启用治疗组。")
    else:
        A.require(T.TEAM, "create")
        doc = frappe.new_doc(T.TEAM)
    doc = C.prepare(doc, values)
    if move:
        row = next((r for r in doc.members if r.name and r.name == move.get("row")), None)
        prior = next((r for r in old.members if row and r.name == row.name), None)
        if not prior or not row.valid_to or row.therapist != prior.therapist:
            A.fail("请选择已在组成员及最后在组日期。")
        try:
            cutoff = day(row.valid_to)
        except ValueError as exc:
            A.fail(str(exc))
        current = M.active_member(old, row.therapist, getdate(), getdate())
        if (
            not old.enabled
            or not current
            or current.name != prior.name
            or cutoff < getdate()
            or (prior.valid_to and cutoff > getdate(prior.valid_to))
        ):
            A.fail("请选择当前在组成员及有效期内的转组日期。")
        teacher = move.get("mentor")
        if teacher and teacher not in C.member_names(dest):
            A.fail("带教老师必须为目标组成员。")
        dest.append(
            "members",
            dict(
                therapist=row.therapist,
                member_role="Member",
                mentor=teacher or None,
                public_alias="成员" + frappe.generate_hash(length=8),
                valid_from=str(cutoff + timedelta(days=1)),
            ),
        )
    stats = impact(old, doc)
    blockers = []
    messages = list(frappe.local.message_log or [])
    try:
        validate(doc)
        if dest:
            validate(dest)
    except frappe.ValidationError as exc:
        blockers.append(str(exc))
    finally:
        frappe.local.message_log = messages
    if old and doc.enabled and doc.team_lead == old.team_lead:
        lead = M.active_member(doc, doc.team_lead, getdate(), getdate())
        before = M.active_member(old, old.team_lead, getdate(), getdate())
        if (
            lead
            and before
            and lead.valid_to
            and (not before.valid_to or getdate(lead.valid_to) < getdate(before.valid_to))
        ):
            blockers.append("组长退组前请指定接任组长。")
    if stats["assignments"] is None:
        blockers.append("无法核验全部关联分派，请联系有权限的科室负责人核对交接。")
    if stats["assignments"]:
        blockers.append("存在跨出成员在组期限的有效分派，请先转派或解除分派。")
    stamp = hashlib.sha256(
        json.dumps(
            [
                frappe.session.user,
                str(getdate()),
                {k: v for k, v in values.items() if k != "review"},
                stats,
            ],
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()
    if not confirm:
        return A.no_store(dict(review=stamp, impact=stats, blockers=blockers))
    if blockers:
        A.fail(blockers[0])
    if (move or "review" in values) and values.get("review") != stamp:
        A.fail("变更内容或业务影响已变化，请重新预览。")
    doc.save()
    A.audit(doc, "治疗组资料维护" if not dest else "成员转入 " + dest.name, reason)
    if dest:
        dest.save()
        A.audit(dest, "接收成员自 " + doc.name, reason)
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))
