"""Authoritative resource selection, frozen rules and personally recorded participation."""

import json
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import therapy_resource_rules as R

STAFF = "Rehab Task Collaborator"
DEVICE = "Rehab Task Equipment"
PLAN_FIELDS = ("rehab_resource_snapshot", "rehab_resource_plan", "rehab_booking_mode")


def native_right(right, user=None):
    user = user or frappe.session.user
    if user == "Guest":
        return False
    if user == "Administrator":
        return True
    account = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True)
    if not account or not account.enabled or account.user_type != "System User":
        return False
    roles = set(frappe.get_roles(user))
    disabled = set(
        frappe.get_all("Role", filters={"name": ["in", sorted(roles)], "disabled": 1}, pluck="name")
    )
    return any(
        row.role in roles - disabled and not row.permlevel and not row.if_owner and row.get(right)
        for row in frappe.get_meta("Rehab Treatment Task").permissions
    )


def checked(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as error:
        frappe.throw(str(error))


def installed():
    return frappe.db.has_column("Rehab Treatment Task", "rehab_resource_snapshot")


def configured(therapy_type, lock=False):
    return checked(R.requirements, frappe.get_doc("Therapy Type", therapy_type, for_update=lock))


def frozen(task):
    raw = task.get("rehab_resource_snapshot")
    if not raw:
        return dict(
            schema="legacy",
            requires_therapist=True,
            therapist_count=1,
            requires_equipment=bool(task.get("equipment")),
            room_buffer=0,
            equipment_buffer=0,
            booking_required=True,
        )
    try:
        value = json.loads(raw)
        if value["schema"] != R.SCHEMA:
            raise ValueError
        return value
    except ValueError, KeyError, TypeError:
        frappe.throw("任务人员资源规则快照无效，请核对原排程。")


def people(task, occupying=True):
    users = [row.therapist for row in task.get("rehab_collaborators") or []]
    if not occupying or frozen(task)["requires_therapist"]:
        users.append(task.assigned_to)
    return sorted(set(filter(None, users)))


def uses_staff(order, exclude=None):
    if isinstance(exclude, str):
        return frozen(frappe.get_doc("Rehab Treatment Task", exclude))["requires_therapist"]
    return configured(order.therapy_type)["requires_therapist"]


def order_condition(table, user):
    if not installed() or not native_right("read", user):
        return "1=0"
    actor = frappe.db.escape(user)
    return f"exists(select 1 from `tabRehab Treatment Task` ct join `tab{STAFF}` cp on cp.parent=ct.name and cp.parenttype='Rehab Treatment Task' and cp.parentfield='rehab_collaborators' where cp.therapist={actor} and ct.rehab_order={table}.name and ct.patient={table}.patient and ct.company={table}.company and ct.department={table}.clinical_department and ct.therapy_type={table}.therapy_type)"


def can_read_order(doc, user):
    condition = order_condition("ro", user)
    return condition != "1=0" and bool(
        frappe.db.sql(
            f"select ro.name from `tabRehab Order` ro where ro.name=%s and ({condition}) limit 1",
            (doc.name,),
        )
    )


def devices(task):
    return sorted(
        set(
            [row.equipment for row in task.get("rehab_equipments") or []]
            + ([task.equipment] if task.get("equipment") else [])
        )
    )


def slot_selection(
    order,
    assignee,
    equipment,
    exclude=None,
    collaborators=None,
    equipment_list=None,
    booking_mode=None,
    lock=False,
):
    old = frappe.get_doc("Rehab Treatment Task", exclude) if isinstance(exclude, str) else None
    from rehab.booking_context import current
    group = current().get('group')
    rules = frozen(old) if old else json.loads(group.plan_json)['rules'] if group else configured(order.therapy_type, lock)
    staff = checked(
        R.identifiers,
        collaborators
        if collaborators is not None
        else [r.therapist for r in old.get("rehab_collaborators") or []]
        if old
        else [],
        "协作治疗师",
    )
    # Legacy changes with a single device retain their original request semantics.
    selected = equipment_list
    if selected is None:
        selected = (
            devices(old)
            if old and old.get("rehab_resource_plan")
            else ([equipment] if equipment else [])
        )
        if old and old.get("rehab_resource_plan") and equipment != old.get("equipment"):
            selected = [n for n in selected if n != old.get("equipment")]
            if equipment:
                selected.append(equipment)
    selected = checked(R.identifiers, selected, "治疗设备")
    mode = booking_mode or (old.get("rehab_booking_mode") if old else None) or "Advance"
    return rules, staff, selected, mode


def assert_staff(user, order, start, end, team=None, lock=True):
    from rehab import scheduling_api as S
    from rehab.admin_qualification import assert_current
    from rehab.roster_absence import assert_available
    from rehab.planning_masters import check_team

    S._therapist(user, order)
    assert_current(
        user, order.company, order.clinical_department, order.therapy_type, start, end, lock
    )
    assert_available(order.company, user, start, end, lock)
    check_team(team, user, order, start, end, lock, validate_mentor=True)
    rows = frappe.db.sql(
        "select name from `tabRehab Staff Shift` where therapist=%s and company=%s and department=%s and therapy_type=%s and enabled=1 and coalesce(credential_reference,'')!='' and coalesce(verified_by,'')!='' and starts_at<=%s and ends_at>=%s limit 1"
        + (" for update nowait" if lock else ""),
        (user, order.company, order.clinical_department, order.therapy_type, start, end),
    )
    if not rows:
        frappe.throw("参与治疗师缺少覆盖本机构、科室、项目和完整治疗时段的已核验班次。")


def assert_slot(
    order,
    assignee,
    start,
    end,
    room,
    equipment=None,
    exclude=None,
    lock=True,
    therapy_team=None,
    collaborators=None,
    equipment_list=None,
    booking_mode=None,
    native_appointment=None,
):
    from rehab import scheduling_api as S
    from rehab.project_equipment import resource_categories
    from rehab.equipment_availability import assert_available
    from rehab.execution_history import occupancy
    from rehab.native_calendar import assert_no_appointments, therapy_sessions
    from rehab.treatment_hold_api import assert_allowed

    rules, staff, names, mode = slot_selection(
        order, assignee, equipment, exclude, collaborators, equipment_list, booking_mode, lock
    )
    if rules["schema"] == "legacy":
        if staff or len(names) > 1 or mode != "Advance":
            frappe.throw("历史任务沿用原单人单设备安排，扩展人员或设备请通过取消后的重新排程处理。")
        return
    if (names and equipment not in names) or (not names and equipment):
        frappe.throw("主设备须属于本次所选设备清单。")
    if lock:
        S._lock_people(order.patient, [assignee, *staff])
        for name in sorted(set([room, *names])):
            frappe.db.sql(
                "select name from `tabRehab Resource` where name=%s for update nowait", (name,)
            )
    room_doc = S._resource(room, "Room", order, lock)
    resources = [S._resource(name, "Equipment", order, lock) for name in names]
    checked(R.selection, rules, assignee, staff, names, resource_categories(resources), mode)
    if mode == "Onsite" and (
        start.date() != now_datetime().date() or start > now_datetime() + timedelta(minutes=30)
    ):
        frappe.throw("现场安排须为站点当日、未来 30 分钟内的时段。")
    for user in staff:
        assert_staff(user, order, start, end, therapy_team, lock)
        assert_allowed(
            order,
            user,
            exclude if isinstance(exclude, str) else None,
            lock=lock,
            starts_at=start,
            ends_at=end,
        )
        assert_no_appointments(
            order.patient, user, start, end, lock, exclude_appointment=native_appointment
        )
        if therapy_sessions([], [user], start, end, lock=lock, limit=1):
            frappe.throw("协作治疗师在所选时段已有原生治疗记录。")
    for resource in resources:
        if (
            resource.get("area")
            and resource.area != room_doc.get("area")
            and not resource.get("portable")
        ):
            frappe.throw("固定设备与治疗场地须属于同一区域。")
        assert_available(resource, start, end + timedelta(minutes=rules["equipment_buffer"]), lock)
    busy = [assignee, *staff] if rules["requires_therapist"] else []
    if occupancy([order.patient], busy, [], start, end, lock, exclude, order.company):
        frappe.throw("患者或参与治疗师在该时段已有占用，请调整安排。")
    from rehab import room_policy
    config=room_policy.policy(room,lock)
    until=end+timedelta(minutes=rules["room_buffer"])
    room_policy.check(config,order.therapy_type,start,until)
    if "capacity" in config:
        room_policy.check_seats(room,config,[(start,until)],lock,exclude)
    for names_, buffer in (([] if "capacity" in config else [room], rules["room_buffer"]), (names, rules["equipment_buffer"])):
        if names_ and occupancy(
            [], [], names_, start, end + timedelta(minutes=buffer), lock, exclude, order.company
        ):
            frappe.throw("场地或设备在治疗及准备时段已有占用，请调整安排。")
    if room_doc.get("native_service_unit") and rules["room_buffer"]:
        from rehab.service_unit_capacity import assert_capacity

        assert_capacity(
            room_doc.native_service_unit,
            order.company,
            [(start, end + timedelta(minutes=rules["room_buffer"]))],
            lock,
            exclude_task=exclude,
            exclude_appointment=native_appointment,
        )


def set_plan(doc, collaborators, equipment_list, mode="Advance", rules=None):
    staff = checked(R.identifiers, collaborators, "协作治疗师")
    names = checked(R.identifiers, equipment_list, "治疗设备")
    doc.set("rehab_collaborators", [dict(therapist=user) for user in staff])
    doc.set(
        "rehab_equipments",
        [
            dict(equipment=name, asset=frappe.db.get_value("Rehab Resource", name, "asset"))
            for name in names
        ],
    )
    from rehab.booking_context import current
    group = current().get('group')
    doc.rehab_resource_snapshot = R.canonical(rules or (json.loads(group.plan_json)['rules'] if group else configured(doc.therapy_type, True)))
    doc.rehab_resource_plan = R.canonical(dict(collaborators=staff, equipment=names))
    doc.rehab_booking_mode = mode


def validate_task(doc, old, action):
    if not installed():
        return
    if action == "schedule" and not doc.get("rehab_resource_snapshot"):
        set_plan(doc, [], [doc.equipment] if doc.get("equipment") else [])
    if not doc.get("rehab_resource_snapshot"):
        return
    if old and doc.rehab_resource_snapshot != old.rehab_resource_snapshot:
        frappe.throw("任务的人员资源规则快照不能改写。", frappe.PermissionError)
    staff = [r.therapist for r in doc.get("rehab_collaborators") or []]
    names = [r.equipment for r in doc.get("rehab_equipments") or []]
    expected = R.canonical(dict(collaborators=sorted(staff), equipment=sorted(names)))
    if doc.rehab_resource_plan != expected:
        frappe.throw("任务资源明细与计划不一致。")
    if old:
        if action not in ("reschedule", "transfer") and any(
            doc.get(k) != old.get(k) for k in PLAN_FIELDS
        ):
            frappe.throw("任务人员资源只能通过改约或转派处理。", frappe.PermissionError)
        if action in ("reschedule", "transfer") and any(
            r.joined_at for r in old.get("rehab_collaborators") or []
        ):
            frappe.throw("协作人员已到场，请先核对本次执行，不能改写原参与安排。")
        before = [
            (r.therapist, r.joined_at, r.left_at) for r in old.get("rehab_collaborators") or []
        ]
        after = [
            (r.therapist, r.joined_at, r.left_at) for r in doc.get("rehab_collaborators") or []
        ]
        if before != after and action not in ("reschedule", "transfer", "participation"):
            frappe.throw("参与情况只能由协作治疗师本人登记。", frappe.PermissionError)
        if action == "participation":
            if (
                old.status != "Accepted"
                or doc.status != old.status
                or any(
                    doc.get(k) != old.get(k)
                    for k in (
                        "assigned_to",
                        "starts_at",
                        "ends_at",
                        "room",
                        "equipment",
                        "accepted_at",
                        "accepted_by",
                        "therapy_session",
                        "closed_at",
                        "closed_by",
                        "close_reason",
                        "therapy_team",
                    )
                )
            ):
                frappe.throw("参与登记不能改变治疗任务状态或安排。", frappe.PermissionError)
    if action in ("schedule", "reschedule", "transfer"):
        order = frappe.get_doc("Rehab Order", doc.rehab_order)
        assert_slot(
            order,
            doc.assigned_to,
            get_datetime(doc.starts_at),
            get_datetime(doc.ends_at),
            doc.room,
            doc.get("equipment"),
            exclude=doc.name if old else None,
            lock=True,
            therapy_team=doc.get("therapy_team"),
            collaborators=staff,
            equipment_list=names,
            booking_mode=doc.rehab_booking_mode,
            native_appointment=doc.get("native_appointment"),
        )


def assert_task(task, start=None, end=None, lock=True):
    if not task.get("rehab_resource_snapshot"):
        return
    from rehab.equipment_availability import assert_available
    from rehab import scheduling_api as S

    order = frappe.get_doc("Rehab Order", task.rehab_order)
    for user in people(task):
        assert_staff(
            user,
            order,
            start or task.starts_at,
            end or task.ends_at,
            task.get("therapy_team"),
            lock,
        )
    for row in task.get("rehab_equipments") or []:
        resource = S._resource(row.equipment, "Equipment", order, lock)
        if (row.asset or None) != (resource.get("asset") or None):
            frappe.throw("设备资产关联与排程快照不一致。")
        assert_available(resource, start or task.starts_at, end or task.ends_at, lock)


def assert_participation(task, starting=False, completing=False):
    rows = task.get("rehab_collaborators") or []
    if not rows:
        return
    if starting and any(not r.joined_at or r.left_at for r in rows):
        frappe.throw("所有协作治疗师须本人确认到场后才能开始治疗。")
    if completing:
        from rehab.execution_api import by_task

        run = by_task(task, True)
        if (
            not run
            or not run.actual_end
            or any(
                not r.joined_at
                or not r.left_at
                or get_datetime(r.joined_at) > get_datetime(run.actual_start)
                or get_datetime(r.left_at) < get_datetime(run.actual_end)
                for r in rows
            )
        ):
            frappe.throw("请先完成协作治疗师的全程参与登记，再完成治疗任务。")


def occupancy_rows(task, start, end, query_start, query_end, patients, users, resources, reference=None, *, include_shared=False):
    """Expand a task into intervals without attributing buffer time to its patient."""
    rules = frozen(task)
    from rehab.booking_context import shares, shared_devices
    common = not include_shared and shares(task, reference)
    result = []
    if start < query_end and end > query_start:
        if task.patient in patients:
            result.append(frappe._dict(patient=task.patient, starts_at=start, ends_at=end))
        for user in (set() if common else set(people(task))) & set(users):
            result.append(frappe._dict(assigned_to=user, starts_at=start, ends_at=end))
    for names, field, buffer in (
        ([task.room], "room", rules["room_buffer"]),
        (devices(task), "equipment", rules["equipment_buffer"]),
    ):
        if common and (field == 'room' or shared_devices(task)):
            continue
        until = end + timedelta(minutes=buffer)
        if start < query_end and until > query_start:
            for name in set(names) & set(resources):
                result.append(frappe._dict({field: name, "starts_at": start, "ends_at": until}))
    return result


def assert_live(task):
    """Running work continues occupying every selected resource after planned end."""
    from rehab import scheduling_api as S

    users, names = people(task), sorted(set([task.room, *devices(task)]))
    S._lock_people(task.patient, people(task, occupying=False))
    for name in names:
        frappe.db.sql(
            "select name from `tabRehab Resource` where name=%s for update nowait", (name,)
        )
    rows = frappe.db.sql(
        "select r.treatment_task from `tabRehab Treatment Execution` r join `tabRehab Treatment Task` t on t.name=r.treatment_task where r.status='Running' and t.name!=%s and (t.assigned_to in %s or t.room in %s or t.equipment in %s or exists(select 1 from `tabRehab Task Collaborator` c where c.parent=t.name and c.parenttype='Rehab Treatment Task' and c.therapist in %s) or exists(select 1 from `tabRehab Task Equipment` e where e.parent=t.name and e.parenttype='Rehab Treatment Task' and e.equipment in %s)) order by r.name limit 20001 for update nowait",
        (
            task.name,
            tuple(users) or ("__none__",),
            tuple(names),
            tuple(names),
            tuple(users) or ("__none__",),
            tuple(names),
        ),
        as_dict=True,
    )
    from rehab.room_policy import live_capacity
    parallel=live_capacity(task)
    if len(rows) > 20000:
        frappe.throw("实际执行范围过大，请缩小范围核对。")
    for row in rows:
        other = frappe.get_doc("Rehab Treatment Task", row.treatment_task)
        from rehab.booking_context import shares, shared_devices
        common = shares(other, task)
        staff_conflict = not common and set(users) & set(people(other))
        resource_conflict = set(names) & set(([other.room] if not (common or parallel) else []) + (devices(other) if not common or not shared_devices(other) else []))
        if staff_conflict or resource_conflict:
            frappe.throw("参与治疗师、场地或设备仍有未结束的实际治疗，请先核对原执行。")
    from rehab.execution_history import occupancy

    now = now_datetime()
    if occupancy(
        [], [], devices(task) if parallel else names, now, now + timedelta(microseconds=1), True, task.name, task.company
    ):
        frappe.throw("场地或设备仍处于占用或结束后准备时段，请完成准备后再开始。")


def protect_master(doc):
    if doc.is_new() or not installed():
        return
    if doc.doctype == "Rehab Resource":
        table, field, name = DEVICE, "equipment", doc.name
    else:
        table, field, name = STAFF, "therapist", doc.get_doc_before_save().therapist
    if frappe.db.sql(
        f"select t.name from `tabRehab Treatment Task` t join `tab{table}` c on c.parent=t.name and c.parenttype='Rehab Treatment Task' where c.{field}=%s and t.status in ('Scheduled','Accepted') limit 1 for update nowait",
        (name,),
    ):
        frappe.throw("该人员或设备仍被协作治疗任务占用，请先处理任务再修改基础资料。")
