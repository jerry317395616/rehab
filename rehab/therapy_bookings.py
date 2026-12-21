"""Fixed-slot recurring visits and source-authorized group enrolment."""
from rehab.function_access import business_whitelist

import json
import re
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import booking_context as X, booking_rules as R, booking_settings as F
from rehab import charge_access as A, scheduling_api as S, therapy_resources as Q
from rehab.assessment_rules import digest
from rehab.booking_store import save
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write

SERIES = "Rehab Booking Series"
GROUP = "Rehab Group Session"
ARRIVAL = "Rehab Group Arrival"
RECEIPT = "Rehab Booking Operation"
PLAN = (
    "rehab_order",
    "assigned_to",
    "collaborators",
    "equipment_list",
    "room",
    "therapy_team",
    "notes",
    "risk_acknowledged",
)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))


def access(planning=False):
    A.staff()
    if not Q.native_right("read") or planning and not S._planner():
        A.fail("当前账号没有对应的治疗任务查看或排程权限。", frappe.PermissionError)
    required = (
        "patient",
        "patient_name",
        "company",
        "department",
        "therapy_type",
        "rehab_order",
        "assigned_to",
        "starts_at",
        "ends_at",
        "room",
        "status",
        "rehab_group_session",
        "rehab_booking_series",
        "equipment",
        "therapy_team",
        "rehab_equipments",
        "rehab_collaborators",
    )
    if not set(required).issubset(A.fields(S.TASK, required)):
        A.fail("当前账号缺少预约及患者来源字段的读取权限。", frappe.PermissionError)


def request(kind, request_id, value):
    access(True)
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", request_id):
        A.fail("请提供有效请求编号。")
    frappe.db.sql("select name from tabUser where name=%s for update", (frappe.session.user,))
    key = digest([frappe.session.user, kind, request_id])
    rows = frappe.db.sql(f"select name from `tab{RECEIPT}` where request_key=%s for update", (key,))
    old = frappe.get_doc(RECEIPT, rows[0][0]) if rows else None
    if old and (old.actor != frappe.session.user or old.request_digest != digest(value)):
        A.fail("请求编号已用于不同内容，请重新打开操作窗口。")
    return key, old


def receipt(kind, key, value, reference, result):
    save(
        frappe.get_doc(
            dict(
                doctype=RECEIPT,
                actor=frappe.session.user,
                kind=kind,
                reference=reference,
                request_key=key,
                request_digest=digest(value),
                source_json=canonical(value),
                outcome_json=canonical(result),
            )
        )
    )
    return A.no_store(result)


def recovered(old):
    value = json.loads(old.outcome_json)
    if old.kind.startswith("Series"):
        series(value["reference"])
    else:
        group(value["reference"])
    return A.no_store({**value, "reused": True})


def plan(data):
    value = A.payload(data, PLAN)
    for key in ("rehab_order", "assigned_to", "room"):
        value[key] = A.text(value.get(key))
    value["collaborators"] = Q.checked(Q.R.identifiers, value.get("collaborators"), "协作治疗师")
    value["equipment_list"] = Q.checked(Q.R.identifiers, value.get("equipment_list"), "治疗设备")
    value["equipment"] = value["equipment_list"][0] if value["equipment_list"] else None
    value["therapy_team"] = A.text(value.get("therapy_team"), empty=True) or None
    value["notes"] = S._rule(S.validate_note, value.get("notes") or "", "排程备注", maximum=2000)
    if value.get("risk_acknowledged") not in (1, True, "1"):
        A.fail("请逐位核对医嘱注意事项并确认排程风险。")
    value["risk_acknowledged"] = 1
    return value


def slot_check(order, value, period, lock=False):
    return S._slot(
        order,
        value["assigned_to"],
        period["starts_at"],
        period["ends_at"],
        value["room"],
        value["equipment"],
        lock=lock,
        therapy_team=value["therapy_team"],
        collaborators=value["collaborators"],
        equipment_list=value["equipment_list"],
        booking_mode="Advance",
    )


def create_task(value, period, request_id, *, require_assignment=False):
    return S.schedule(**value, **period, request_id=request_id, booking_mode="Advance",
                      require_assignment=require_assignment)["task"][
        "name"
    ]


def batch_data(data):
    value = A.payload(
        data,
        (
            "plan",
            "start_date",
            "end_date",
            "weekdays",
            "starts_at",
            "ends_at",
            "count",
            "slot",
            "skip_conflicts",
        ),
    )
    value["plan"] = plan(value.get("plan"))
    value["skip_conflicts"] = A.switch(value.get("skip_conflicts", False))
    for key in ("start_date", "end_date"):
        value[key] = str(F.checked(R.day, value.get(key)))
    for key in ("starts_at", "ends_at"):
        if value.get(key) is not None:
            value[key] = str(F.checked(R.clock, value[key]))
    return value


def batch_preview(value, lock=False):
    access(True)
    p = value["plan"]
    order = S._order(p["rehab_order"], lock=lock, planning=True)
    doc = A.checked("Therapy Type", order.therapy_type)
    F.field_access("read")
    recurrence = {
        key: value.get(key)
        for key in ("start_date", "end_date", "weekdays", "starts_at", "ends_at", "count")
    }
    if value.get("slot"):
        chosen = next(
            (
                r
                for r in doc.get("rehab_fixed_slots") or []
                if r.name == value["slot"] and r.enabled
            ),
            None,
        )
        if not chosen or (chosen.company, chosen.department) != (
            order.company,
            order.clinical_department,
        ):
            A.fail("所选固定时段不可用或不属于当前机构科室。")
        recurrence.update(
            weekdays=[chosen.weekday], starts_at=chosen.starts_at, ends_at=chosen.ends_at
        )
    periods = F.checked(R.recurrence, **recurrence)
    rules = Q.configured(order.therapy_type, lock)
    F.checked(
        R.assert_distinct,
        periods,
        rules["room_buffer"],
        rules["equipment_buffer"] if p["equipment_list"] else 0,
    )
    used = frappe.db.count(
        S.TASK, {"rehab_order": order.name, "status": ["in", [*S.ACTIVE, "Completed"]]}
    )
    remaining = max(0, order.sessions_planned - used)
    if value.get("workbench"):
        from rehab import booking_authorization, booking_console, dispatch_console
        from rehab.prescription_policy import rules as prescription

        remaining = min(remaining, dispatch_console.counts(order, lock=lock)["remaining"])
        duration = booking_console.duration_for_booking(order, prescription(order))
    valid, result = [], []
    from rehab.prescription_policy import assert_plan

    for index, period in enumerate(periods):
        reason = None
        messages = list(frappe.local.message_log or [])
        try:
            if len(valid) >= remaining:
                A.fail("已达到医嘱剩余可安排次数。")
            if value.get("workbench"):
                start = period["starts_at"]
                booking_authorization.require(order, lock=lock, appointment_date=start.date())
                if not duration or period["ends_at"] - start != timedelta(minutes=duration):
                    A.fail("时长与医嘱不一致，请重新选择可约时段。")
                booking_console.assignment(order, start, p["assigned_to"], p["therapy_team"], lock)
            slot_check(order, p, period, lock)
            assert_plan(
                order,
                [
                    dict(job=str(n), equipment=p["equipment"], **row)
                    for n, row in enumerate([*valid, period])
                ],
                lock,
            )
        except frappe.PermissionError:
            raise
        except frappe.ValidationError as error:
            reason = str(error)
        finally:
            frappe.local.message_log = messages
        result.append(
            dict(
                index=index,
                starts_at=str(period["starts_at"]),
                ends_at=str(period["ends_at"]),
                available=reason is None,
                reason=reason or "校验通过",
            )
        )
        if reason is None:
            valid.append(period)
    state = dict(
        actor=frappe.session.user,
        payload=value,
        order_modified=str(order.modified),
        therapy_modified=str(doc.modified),
        rows=result,
    )
    return dict(
        rows=result,
        available=sum(r["available"] for r in result),
        remaining=remaining,
        can_confirm=bool(valid)
        and (bool(value["skip_conflicts"]) or all(r["available"] for r in result)),
        preview_token=digest(state),
        timezone=frappe.utils.get_system_timezone(),
    )


@business_whitelist(methods=["POST"])
def preview_batch(data):
    return A.no_store(batch_preview(batch_data(data)))


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def confirm_batch(data, preview_token, request_id):
    return commit_series(batch_data(data), preview_token, request_id)


def commit_series(value, preview_token, request_id):
    key, old = request("SeriesCreate", request_id, dict(data=value, preview_token=preview_token))
    if old:
        return recovered(old)
    preview = batch_preview(value, True)
    if preview["preview_token"] != preview_token or not preview["can_confirm"]:
        A.fail("可用时段或医嘱次数已经变化，请重新预览。", frappe.TimestampMismatchError)
    order = S._order(value["plan"]["rehab_order"], lock=True, planning=True)
    record = save(
        frappe.get_doc(
            dict(
                doctype=SERIES,
                therapy_type=order.therapy_type,
                rehab_order=order.name,
                patient=order.patient,
                company=order.company,
                created_by=frappe.session.user,
                planned_count=preview["available"],
                plan_json=canonical(value),
            )
        )
    )
    tasks = []
    with X.operation(series=record.name):
        for row in preview["rows"]:
            if row["available"]:
                tasks.append(
                    create_task(
                        value["plan"],
                        {k: row[k] for k in ("starts_at", "ends_at")},
                        digest([request_id, row["index"]]),
                        require_assignment=bool(value.get("workbench")),
                    )
                )
    return receipt(
        "SeriesCreate",
        key,
        dict(data=value, preview_token=preview_token),
        record.name,
        dict(
            reference=record.name,
            tasks=tasks,
            created=len(tasks),
            skipped=[r for r in preview["rows"] if not r["available"]],
            reused=False,
            billing_created=False,
        ),
    )


def series(name, lock=False):
    access()
    doc = frappe.get_doc(SERIES, A.text(name), for_update=lock)
    order = S._order(doc.rehab_order)
    A.checked("Therapy Type", doc.therapy_type)
    if (doc.patient, doc.company, doc.therapy_type) != (
        order.patient,
        order.company,
        order.therapy_type,
    ):
        A.fail("批量预约与原医嘱不一致。")
    return doc


def group(name, lock=False):
    access()
    doc = frappe.get_doc(GROUP, A.text(name), for_update=lock)
    for dt, value in (
        ("Therapy Type", doc.therapy_type),
        ("Company", doc.company),
        ("Medical Department", doc.department),
        ("Rehab Resource", doc.room),
    ):
        A.checked(dt, value)
    return doc


def member_rows(doc, all_members=False):
    filters = {"rehab_group_session" if doc.doctype == GROUP else "rehab_booking_series": doc.name}
    names = frappe.get_all(
        S.TASK, filters=filters, pluck="name", order_by="name", limit_page_length=51
    )
    if len(names) > 50:
        A.fail("本场次或批次任务过多，不能截断处理。")
    rows = []
    visible = set(frappe.get_list(S.TASK, filters=filters, pluck="name", limit_page_length=51))
    if all_members and visible != set(names):
        A.fail(
            "当前账号不能处理全部患者任务，请由具有完整范围权限的人员操作。", frappe.PermissionError
        )
    for name in names:
        if name in visible:
            rows.append(S._read(name))
    return rows


def public_group(doc, include_members=True):
    members = member_rows(doc) if include_members else []
    total = frappe.db.count(
        S.TASK, {"rehab_group_session": doc.name, "status": ["in", [*S.ACTIVE, "Completed"]]}
    )
    value = {
        key: str(doc.get(key)) if key in ("starts_at", "ends_at", "modified") else doc.get(key)
        for key in (
            "name",
            "therapy_type",
            "company",
            "department",
            "assigned_to",
            "room",
            "starts_at",
            "ends_at",
            "capacity",
            "equipment_mode",
            "status",
            "modified",
        )
    }
    value.update(
        enrolled=total,
        visible_members=len(members),
        can_manage=S._planner(),
        enrollment_open=doc.status == "Open" and now_datetime() < get_datetime(doc.starts_at),
        plan=dict(equipment_list=json.loads(doc.plan_json).get("equipment_list", [])),
        members=[public_member(t) for t in members],
    )
    return value


def public_member(task):
    from rehab.treatment_bookings import history

    bookings = history(task)
    arrival = (
        frappe.db.get_value(
            ARRIVAL,
            {"treatment_task": task.name, "booking": bookings[-1].name},
            ["arrived_at", "actor"],
            as_dict=True,
        )
        if bookings
        else None
    )
    return dict(
        name=task.name,
        patient_name=task.patient_name,
        rehab_order=task.rehab_order,
        status=task.status,
        modified=str(task.modified),
        starts_at=str(task.starts_at),
        ends_at=str(task.ends_at),
        arrived_at=str(arrival.arrived_at) if arrival else None,
        can_arrive=bool(
            task.status in S.ACTIVE
            and (S._planner() or frappe.session.user in Q.people(task, False))
        ),
    )


@business_whitelist()
def get_groups(therapy_type, date_from=None, date_to=None, current=1, page_size=20):
    access()
    A.checked("Therapy Type", therapy_type)
    companies = A.query("Company", fields=["name"], limit=501)
    if len(companies) > 500:
        A.fail("机构范围过大，请先限定权限。")
    first = F.checked(R.day, date_from) if date_from else now_datetime().date() - timedelta(days=30)
    last = F.checked(R.day, date_to) if date_to else now_datetime().date() + timedelta(days=366)
    if last < first or (last - first).days > 730:
        A.fail("请选择不超过两年的场次日期范围。")
    size = A.integer(page_size, 1, 100)
    offset = (A.integer(current, 1, 100000) - 1) * size
    departments = A.query("Medical Department", fields=["name"], limit=1001)
    rooms = A.query(
        "Rehab Resource", fields=["name"], filters={"resource_type": "Room"}, limit=1001
    )
    if len(departments) > 1000 or len(rooms) > 1000:
        A.fail("科室或场地范围过大，请先限定机构权限。")
    filters = dict(
        therapy_type=therapy_type,
        company=["in", [r.name for r in companies]],
        department=["in", [r.name for r in departments]],
        room=["in", [r.name for r in rooms]],
        starts_at=["between", [str(first) + " 00:00:00", str(last) + " 23:59:59"]],
    )
    total = frappe.db.count(GROUP, filters) if companies and departments and rooms else 0
    docs = (
        frappe.get_all(
            GROUP,
            filters=filters,
            pluck="name",
            order_by="starts_at desc,name",
            limit_start=offset,
            limit_page_length=size,
        )
        if total
        else []
    )
    result = []
    for name in docs:
        try:
            item = group(name)
        except frappe.PermissionError:
            continue
        value = public_group(item, False)
        value.pop("members")
        value.pop("plan")
        result.append(value)
    return A.no_store(dict(data=result, success=True, total=total))


@business_whitelist()
def get_group(name):
    return A.no_store(public_group(group(name)))


@business_whitelist()
def get_series(therapy_type, current=1, page_size=20):
    access()
    A.checked("Therapy Type", therapy_type)
    size = A.integer(page_size, 1, 100)
    offset = (A.integer(current, 1, 100000) - 1) * size
    permitted = S._query_for(S.TASK, frappe.session.user)
    where = f"name in ({permitted}) and therapy_type=%s and coalesce(rehab_booking_series,'')!=''"
    total = frappe.db.sql(
        f"select count(distinct rehab_booking_series) from `tab{S.TASK}` where " + where,
        (therapy_type,),
    )[0][0]
    rows = frappe.db.sql(
        f"select rehab_booking_series name,patient_name,rehab_order,count(*) total,min(starts_at) starts_at,max(ends_at) ends_at from `tab{S.TASK}` where "
        + where
        + " group by rehab_booking_series,patient_name,rehab_order order by ends_at desc,name limit %s offset %s",
        (therapy_type, size, offset),
        as_dict=True,
    )
    return A.no_store(dict(data=rows, success=True, total=total))


def assert_enrollment(doc):
    if doc.status != "Open" or now_datetime() >= get_datetime(doc.starts_at):
        A.fail("本场次已开始或已取消，不能再加入患者。")
    task_ids = frappe.get_all(S.TASK, filters={"rehab_group_session": doc.name}, pluck="name")
    if task_ids and frappe.db.exists(
        "Rehab Treatment Execution", {"treatment_task": ["in", task_ids]}
    ):
        A.fail("场次已有实际执行，不能再变更名单。")


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def create_group(data, request_id):
    value = A.payload(data, ("plan", "starts_at", "ends_at", "capacity"))
    value["plan"] = plan(value.get("plan"))
    key, old = request("GroupCreate", request_id, value)
    if old:
        return recovered(old)
    p = value["plan"]
    order = S._order(p["rehab_order"], lock=True, planning=True)
    project = A.checked("Therapy Type", order.therapy_type)
    F.field_access("read")
    if not project.get("rehab_group_enabled"):
        A.fail("此治疗项目未启用团体治疗。")
    cap = F.checked(
        R.integer,
        value.get("capacity"),
        1,
        project.get("rehab_group_capacity") or 1,
        "本场人数上限",
    )
    room = S._resource(p["room"], "Room", order, True)
    from rehab.room_policy import policy
    seats=policy(room.name,True).get("capacity")
    if seats and cap>seats:
        A.fail("本场人数上限不能超过治疗场地容量。")
    if room.get("native_service_unit"):
        from rehab.service_unit_capacity import unit

        _, capacity = unit(room.native_service_unit, order.company, True)
        if cap > capacity:
            A.fail("本场人数上限不能超过场地对应的原生医疗服务单元容量。")
    start, end = S._rule(S.interval, value.get("starts_at"), value.get("ends_at"))
    rules = Q.configured(order.therapy_type, True)
    record = save(
        frappe.get_doc(
            dict(
                doctype=GROUP,
                therapy_type=order.therapy_type,
                company=order.company,
                department=order.clinical_department,
                assigned_to=p["assigned_to"],
                room=p["room"],
                starts_at=start,
                ends_at=end,
                capacity=cap,
                status="Open",
                equipment_mode=project.get("rehab_group_equipment_mode") or "PerPatient",
                created_by=frappe.session.user,
                plan_json=canonical({**p, "rules": rules}),
            )
        )
    )
    assert_enrollment(record)
    with X.operation(group=record):
        name = create_task(p, dict(starts_at=start, ends_at=end), digest([request_id, "first"]))
    return receipt(
        "GroupCreate",
        key,
        value,
        record.name,
        dict(reference=record.name, tasks=[name], reused=False, billing_created=False),
    )


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def add_member(name, expected_modified, data, request_id):
    value = A.payload(data, ("rehab_order", "equipment_list", "risk_acknowledged"))
    payload = dict(name=name, expected_modified=expected_modified, data=value)
    key, old = request("GroupAdd", request_id, payload)
    if old:
        return recovered(old)
    doc = group(name, True)
    A.version(doc, expected_modified)
    assert_enrollment(doc)
    if frappe.db.count(S.TASK, {"rehab_group_session": doc.name}) >= 50:
        A.fail("本场历史预约已达 50 条，请保留本场记录并新建场次。")
    if (
        frappe.db.count(
            S.TASK, {"rehab_group_session": doc.name, "status": ["in", [*S.ACTIVE, "Completed"]]}
        )
        >= doc.capacity
    ):
        A.fail("本场次人数已满。")
    order = S._order(value.get("rehab_order"), lock=True, planning=True)
    if (order.therapy_type, order.company, order.clinical_department) != (
        doc.therapy_type,
        doc.company,
        doc.department,
    ):
        A.fail("患者医嘱须与场次的项目、机构和科室一致。")
    from rehab.patient_history_scope import expanded

    if frappe.db.exists(
        S.TASK,
        {
            "rehab_group_session": doc.name,
            "patient": ["in", expanded([order.patient])],
            "status": ["in", [*S.ACTIVE, "Completed"]],
        },
    ):
        A.fail("同一患者不能重复加入本场次。")
    p = json.loads(doc.plan_json)
    p = {key: p.get(key) for key in PLAN}
    p.update(
        rehab_order=order.name,
        risk_acknowledged=value.get("risk_acknowledged"),
        notes="团体场次加入：" + doc.name,
    )
    selected = Q.checked(Q.R.identifiers, value.get("equipment_list"), "患者所用设备")
    if doc.equipment_mode == "Shared":
        if selected and selected != p["equipment_list"]:
            A.fail("本场使用共享设备，须沿用场次设备清单。")
    else:
        p["equipment_list"] = selected
    p = plan(p)
    with X.operation(group=doc):
        task = create_task(
            p, dict(starts_at=doc.starts_at, ends_at=doc.ends_at), digest([request_id, "member"])
        )
    # Bump the roster version under the same group lock; never update clinical tasks to do so.
    save(doc)
    return receipt(
        "GroupAdd",
        key,
        payload,
        doc.name,
        dict(reference=doc.name, tasks=[task], reused=False, billing_created=False),
    )


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def arrive(name, expected_modified, patient_confirmed=0):
    access()
    task = S._read(name)
    if not task.get("rehab_group_session") or task.status not in S.ACTIVE:
        A.fail("请选择仍有效的团体患者预约。")
    group(task.rehab_group_session, True)
    task = S._read(name)
    A.version(task, expected_modified)
    if not (S._planner() or frappe.session.user in Q.people(task, False)):
        A.fail("当前账号不能登记此患者到场。", frappe.PermissionError)
    now = now_datetime()
    if (
        patient_confirmed not in (1, True, "1")
        or now.date() != get_datetime(task.starts_at).date()
        or not get_datetime(task.starts_at) - timedelta(minutes=60)
        <= now
        < get_datetime(task.ends_at)
    ):
        A.fail("请核对患者；到场登记须在站点当日、开始前 60 分钟至本场结束之间。")
    from rehab.treatment_bookings import history

    booking = history(task, True)[-1]
    arrival_key = digest([task.name, booking.name])
    if not frappe.db.exists(ARRIVAL, {"arrival_key": arrival_key}):
        save(
            frappe.get_doc(
                dict(
                    doctype=ARRIVAL,
                    group_session=task.rehab_group_session,
                    treatment_task=task.name,
                    booking=booking.name,
                    actor=frappe.session.user,
                    arrived_at=now,
                    arrival_key=arrival_key,
                )
            )
        )
    return A.no_store(dict(arrived=True, member=public_member(task)))


def assert_arrived(task):
    if task.get("rehab_group_session"):
        from rehab.treatment_bookings import history

        bookings = history(task, True)
        if not bookings or not frappe.db.exists(
            ARRIVAL, {"treatment_task": task.name, "booking": bookings[-1].name}
        ):
            A.fail("此团体患者尚未完成当前预约版本的到场登记。")
