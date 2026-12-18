"""Aggregate existing impact confirmations without bypassing a patient's clinical gates."""
from rehab.function_access import business_whitelist

from datetime import timedelta

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import booking_context as X, booking_rules as R, charge_access as A
from rehab import scheduling_api as S, schedule_change_api as C, therapy_bookings as B
from rehab.assessment_rules import digest
from rehab.booking_store import save
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write


def source(kind, reference, lock=False):
    B.access(True)
    if kind == "Group":
        return B.group(reference, lock)
    if kind == "Series":
        return B.series(reference, lock)
    A.fail("请选择团体场次或批量预约。")


def eligible(doc):
    return [
        task
        for task in B.member_rows(doc, all_members=True)
        if task.status in S.ACTIVE
        and (
            doc.doctype == B.GROUP
            or get_datetime(task.starts_at) >= now_datetime().replace(second=0, microsecond=0)
        )
    ]


@business_whitelist(methods=["POST"])
def get_context(kind, reference):
    doc = source(kind, reference)
    rows = []
    for task in eligible(doc):
        context = C.get_options(task.name)
        rows.append(
            dict(
                name=task.name,
                patient_name=task.patient_name,
                modified=str(task.modified),
                starts_at=str(task.starts_at),
                ends_at=str(task.ends_at),
                episodes=context["episodes"],
            )
        )
    return A.no_store(
        dict(
            reference=doc.name,
            modified=str(doc.modified),
            tasks=rows,
            timezone=frappe.utils.get_system_timezone(),
        )
    )


def values(data):
    value = A.payload(
        data,
        (
            "kind",
            "reference",
            "expected_modified",
            "action",
            "tasks",
            "shift_days",
            "starts_at",
            "ends_at",
            "next_step",
        ),
    )
    if value.get("action") not in ("Reschedule", "Cancel"):
        A.fail("请选择改约或取消。")
    if not isinstance(value.get("tasks"), list) or not 1 <= len(value["tasks"]) <= 50:
        A.fail("请勾选 1 至 50 个尚未执行的预约。")
    names = set()
    for row in value["tasks"]:
        row = A.payload(row, ("name", "modified", "episode"))
        if row.get("name") in names:
            A.fail("任务不能重复。")
        names.add(row.get("name"))
        for field in ("name", "modified", "episode"):
            A.text(row.get(field))
    return value


def prepare(value):
    doc = source(value.get("kind"), value.get("reference"), True)
    A.version(doc, value.get("expected_modified"))
    available = {task.name: task for task in eligible(doc)}
    requested = {row["name"]: row for row in value["tasks"]}
    if (
        not set(requested).issubset(available)
        or doc.doctype == B.GROUP
        and set(requested) != set(available)
    ):
        A.fail(
            "本场或本批任务名单已经变化；团体操作须包含全部尚未执行的预约。",
            frappe.TimestampMismatchError,
        )
    if value["action"] == "Reschedule" and doc.doctype == B.GROUP:
        members = B.member_rows(doc, all_members=True)
        if any(t.status == "Completed" for t in members) or frappe.db.exists(
            "Rehab Treatment Execution", {"treatment_task": ["in", [t.name for t in members]]}
        ):
            A.fail("场次已有实际执行，不能统一改约；请保留历史并另建场次。")
        start, end = S._rule(S.interval, value.get("starts_at"), value.get("ends_at"))
        doc.starts_at, doc.ends_at = start, end
    delta = None
    if value["action"] == "Reschedule" and doc.doctype == B.SERIES:
        delta = B.F.checked(R.integer, value.get("shift_days"), -366, 366, "平移天数")
        if not delta:
            A.fail("请选择非零平移天数。")
    proposals = []
    for name in sorted(requested):
        task = available[name]
        A.version(task, requested[name]["modified"])
        proposal = dict(
            action=value["action"],
            name=name,
            expected_modified=str(task.modified),
            episode=requested[name]["episode"],
        )
        if value["action"] == "Cancel":
            proposal["next_step"] = value.get("next_step")
        else:
            proposal.update(
                starts_at=str(
                    doc.starts_at
                    if doc.doctype == B.GROUP
                    else get_datetime(task.starts_at) + timedelta(days=delta)
                ),
                ends_at=str(
                    doc.ends_at
                    if doc.doctype == B.GROUP
                    else get_datetime(task.ends_at) + timedelta(days=delta)
                ),
                room=task.room,
                equipment=task.equipment,
                therapy_team=task.get("therapy_team"),
                collaborators=[r.therapist for r in task.get("rehab_collaborators") or []],
                equipment_list=B.Q.devices(task),
                booking_mode=task.get("rehab_booking_mode") or "Advance",
            )
        proposals.append(proposal)
    return doc, available, proposals


def combined_checks(doc, tasks, proposals):
    if proposals[0]["action"] != "Reschedule":
        return
    from rehab import prescription_policy as P

    by_order = {}
    for row in proposals:
        by_order.setdefault(tasks[row["name"]].rehab_order, []).append(row)
    for order_name, rows in by_order.items():
        order = S._order(order_name, lock=True, planning=True)
        ledger = P.Ledger(order, True)
        P.validate(
            order,
            [
                *ledger.occurrences([r["name"] for r in rows]),
                *[
                    dict(
                        key=r["name"],
                        start=get_datetime(r["starts_at"]),
                        end=get_datetime(r["ends_at"]),
                        equipment=bool(r.get("equipment")),
                    )
                    for r in rows
                ],
            ],
        )
    if doc.doctype == B.SERIES:
        periods = []
        for row in proposals:
            task = tasks[row["name"]]
            rules = B.Q.frozen(task)
            periods.append(
                dict(
                    starts_at=get_datetime(row["starts_at"]),
                    ends_at=get_datetime(row["ends_at"]),
                    patient=task.patient,
                    people=B.Q.people(task),
                    rooms=[task.room],
                    devices=B.Q.devices(task),
                    room_buffer=rules["room_buffer"],
                    equipment_buffer=rules["equipment_buffer"],
                )
            )
        B.F.checked(R.assert_changes, periods)
    from rehab.service_unit_capacity import assert_capacity

    from rehab import room_policy
    units = {}
    rooms = {}
    for row in proposals:
        room = frappe.get_doc("Rehab Resource", row["room"])
        rules = B.Q.frozen(tasks[row["name"]])
        rooms.setdefault(room.name,[]).append((get_datetime(row["starts_at"]),get_datetime(row["ends_at"])+timedelta(minutes=rules["room_buffer"])))
        if room.get("native_service_unit"):
            units.setdefault(room.native_service_unit, []).append(
                (
                    get_datetime(row["starts_at"]),
                    get_datetime(row["ends_at"]) + timedelta(minutes=rules["room_buffer"]),
                )
            )
    for name, proposed in rooms.items():
        room_policy.check_seats(name,room_policy.policy(name,True),proposed,True,[r["name"] for r in proposals])
    for unit, periods in units.items():
        assert_capacity(
            unit,
            tasks[proposals[0]["name"]].company,
            periods,
            True,
            exclude_task=[r["name"] for r in proposals],
        )


def preview_value(value):
    doc, tasks, proposals = prepare(value)
    with X.operation(
        group=doc if doc.doctype == B.GROUP else None,
        changing_group=doc.doctype == B.GROUP,
        change_names=[r["name"] for r in proposals],
    ):
        combined_checks(doc, tasks, proposals)
        previews = [C.preview(**row) for row in proposals]
    token = digest(dict(actor=frappe.session.user, value=value, previews=previews))
    return doc, tasks, proposals, previews, token


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def preview(data):
    value = values(data)
    doc, tasks, proposals, previews, token = preview_value(value)
    return A.no_store(
        dict(
            preview_token=token,
            rows=[
                dict(
                    name=row["name"],
                    patient_name=tasks[row["name"]].patient_name,
                    starts_at=row.get("starts_at"),
                    ends_at=row.get("ends_at"),
                    targets=p["targets"],
                    impacts=p["impacts"],
                )
                for row, p in zip(proposals, previews)
            ],
            billing_created=False,
            external_notifications_sent=False,
        )
    )


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def confirm(data, preview_token, reason, request_id, acknowledged=0, targets_confirmed=0):
    value = values(data)
    reason = A.text(reason, 2000)
    if acknowledged not in (1, True, "1") or targets_confirmed not in (1, True, "1"):
        A.fail("请核对逐位患者的影响范围和通知对象。")
    payload = dict(data=value, preview_token=preview_token, reason=reason)
    key, old = B.request(value.get("kind", "") + "Change", request_id, payload)
    if old:
        return B.recovered(old)
    doc, tasks, proposals, previews, token = preview_value(value)
    if token != preview_token:
        A.fail("原预约或影响范围已变化，请重新预览。", frappe.TimestampMismatchError)
    outcomes = []
    with X.operation(
        group=doc if doc.doctype == B.GROUP else None,
        changing_group=doc.doctype == B.GROUP,
        change_names=[r["name"] for r in proposals],
    ):
        for row, p in zip(proposals, previews):
            outcomes.append(
                C.confirm(
                    **row,
                    preview_token=p["preview_token"],
                    reason=reason,
                    request_id=digest([request_id, row["name"]]),
                    acknowledged=1,
                    targets_confirmed=1,
                )
            )
        if doc.doctype == B.GROUP:
            if value["action"] == "Cancel":
                doc.status = "Cancelled"
            save(doc)
    return B.receipt(
        value["kind"] + "Change",
        key,
        payload,
        doc.name,
        dict(
            reference=doc.name,
            changed=len(outcomes),
            tasks=[r["name"] for r in proposals],
            reused=False,
            billing_created=False,
        ),
    )
