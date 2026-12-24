"""Console entry points for single treatment bookings and personal collaboration."""
from rehab.function_access import business_whitelist, business_functions

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import charge_access as A, scheduling_api as S, therapy_resources as Q
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write


def _can_plan():
    from rehab.medical_staff import lead_calendar_only

    return S._planner() and not lead_calendar_only()


@business_whitelist()
def get_context(therapy_type):
    A.checked("Therapy Type", therapy_type)
    return A.no_store(
        dict(can_read=Q.native_right("read"), can_plan=Q.native_right("read") and _can_plan())
    )


def access(therapy_type):
    A.checked("Therapy Type", therapy_type)
    if not Q.native_right("read"):
        A.fail("当前账号没有治疗任务读取权限。", frappe.PermissionError)
    S._access()


@business_whitelist()
def get_tasks(therapy_type, current=1, page_size=20, status=None, rehab_order=None):
    from rehab.medical_staff import lead_calendar_scope

    access(therapy_type)
    filters = dict(therapy_type=therapy_type)
    scope = lead_calendar_scope()
    if scope == ():
        return A.no_store(dict(data=[], total=0, success=True))
    if scope:
        filters.update(company=scope[0], department=scope[1])
    if rehab_order:
        source = A.checked("Rehab Order", rehab_order)
        if scope and scope != (source.company, source.clinical_department):
            A.fail("当前医嘱不在本人的机构和科室范围内。", frappe.PermissionError)
        if source.therapy_type != therapy_type:
            A.fail("医嘱与治疗项目不一致。")
        filters["rehab_order"] = source.name
    if status:
        if status not in (*S.ACTIVE, *S.CLOSED):
            A.fail("任务状态无效。")
        filters["status"] = status
    size = A.integer(page_size, 1, 100)
    rows = frappe.get_list(
        S.TASK,
        filters=filters,
        fields=list(S.FIELDS),
        order_by="starts_at desc,name",
        limit_start=(A.integer(current, 1, 100000) - 1) * size,
        limit_page_length=size,
    )
    total = frappe.get_list(
        S.TASK, filters=filters, fields=[{"COUNT": "name", "as": "total"}], order_by=None
    )
    return A.no_store(dict(data=rows, total=int(total[0].total) if total else 0, success=True))


@business_whitelist()
def search_orders(therapy_type, keyword=""):
    access(therapy_type)
    if not _can_plan():
        S._deny()
    A.require("Rehab Order", "read")
    keyword = A.text(keyword, 100, empty=True)
    rows = A.query(
        "Rehab Order",
        fields=["name", "patient_name", "patient", "status"],
        filters={
            "therapy_type": therapy_type,
            "status": ["in", ["Pending Review", "Awaiting Signature", "Authorized"]],
        },
        or_filters={
            "name": ["like", "%" + keyword + "%"],
            "patient_name": ["like", "%" + keyword + "%"],
        },
        order_by="modified desc",
        limit=30,
    )
    return A.no_store(
        [dict(value=r.name, label=f"{r.patient_name or r.patient} · {r.name}") for r in rows]
    )


@business_whitelist()
def get_planning(rehab_order):
    if not _can_plan():
        S._deny()
    result = S.get_planning_options(rehab_order)
    A.checked("Therapy Type", result["order"]["therapy_type"])
    required = (
        *Q.R.FIELDS,
        "rehab_requires_therapist",
        "rehab_requires_equipment",
        "rehab_equipment_types",
    )
    if not set(required).issubset(A.fields("Therapy Type", required)) or not {
        "equipment_type",
        "quantity",
    }.issubset(
        A.fields(
            "Rehab Therapy Equipment Type", ("equipment_type", "quantity"), parent="Therapy Type"
        )
    ):
        A.fail("当前账号缺少治疗项目排程规则字段的读取权限。", frappe.PermissionError)
    result["rules"] = Q.configured(result["order"]["therapy_type"])
    return A.no_store(result)


@business_whitelist(methods=["POST"])
def schedule(data):
    if not _can_plan():
        S._deny()
    value = A.payload(
        data,
        (
            "rehab_order",
            "assigned_to",
            "collaborators",
            "equipment_list",
            "starts_at",
            "ends_at",
            "room",
            "therapy_team",
            "booking_mode",
            "notes",
            "risk_acknowledged",
            "request_id",
        ),
    )
    names = Q.checked(Q.R.identifiers, value.get("equipment_list"), "治疗设备")
    return S.schedule(
        **{key: value[key] for key in value if key != "equipment_list"},
        equipment=names[0] if names else None,
        equipment_list=names,
    )


@business_whitelist()
def get_task(name):
    from rehab.medical_staff import lead_calendar_scope

    task = S._read(name)
    scope = lead_calendar_scope()
    if scope is not None and scope != (task.company, task.department):
        A.fail("当前预约不在本人的机构和科室范围内。", frappe.PermissionError)
    result = S.get_task(name)
    from rehab.execution_charging import task_status

    from rehab.booking_console import labels
    from rehab.schedule_workbench_api import resource_directory

    visible = result["task"]
    if visible.get("assigned_to"):
        visible["therapist_label"] = labels([visible["assigned_to"]]).get(visible["assigned_to"])
    devices = visible.get("rehab_equipments") or []
    if devices:
        resources = resource_directory(
            {"company": task.company, "department": task.department},
            [item["equipment"] for item in devices if item.get("equipment")],
        )
        for item in devices:
            if item.get("equipment") in resources:
                item["equipment_label"] = resources[item["equipment"]].resource_name

    result["billing"] = task_status(task)
    row = next(
        (r for r in task.get("rehab_collaborators") or [] if r.therapist == frappe.session.user),
        None,
    )
    participant = bool(row and "Rehab Therapist" in business_functions())
    from rehab.schedule_change_api import can_manage, can_read

    if not can_manage() or not can_read(task):
        result["capabilities"].update(can_reschedule=False, can_cancel=False)
    result["user"] = frappe.session.user
    result["capabilities"].update(
        can_join=bool(participant and not row.joined_at and task.status == "Accepted"),
        can_leave=bool(
            participant and row.joined_at and not row.left_at and task.status == "Accepted"
        ),
    )
    result["sessions"] = []
    if result["capabilities"]["can_complete"] and A.can("Therapy Session", "read"):
        result["sessions"] = A.query(
            "Therapy Session",
            fields=["name"],
            filters={"rehab_treatment_task": task.name, "docstatus": 1},
            limit=30,
        )
    return A.no_store(result)


@business_whitelist(methods=["POST"])
@atomic
@controlled_write
def participation(name, expected_modified, action):
    task, order = S._locked_task(name, expected_modified)
    row = next(
        (r for r in task.get("rehab_collaborators") or [] if r.therapist == frappe.session.user),
        None,
    )
    if not row or "Rehab Therapist" not in business_functions() or task.status != "Accepted":
        S._deny("只有本任务的协作治疗师可以本人登记参与情况。")
    before = S._snapshot(task)
    now = now_datetime()
    if action == "join":
        if row.joined_at or row.left_at:
            A.fail("已登记到场，请刷新查看。")
        if not get_datetime(task.starts_at) <= now < get_datetime(task.ends_at):
            A.fail("请在排定治疗时段内本人确认到场。")
        Q.assert_staff(
            frappe.session.user, order, now, task.ends_at, task.get("therapy_team"), True
        )
        Q.assert_live(task)
        row.joined_at = now
    elif action == "leave":
        if not row.joined_at or row.left_at:
            A.fail("请先确认到场，且不能重复结束参与。")
        from rehab.execution_api import by_task

        run = by_task(task, True)
        if run and run.status == "Running":
            A.fail("本次治疗尚未结束，请由主治疗师登记实际结束后再结束参与。")
        row.left_at = now
    else:
        A.fail("参与操作无效。")
    before["participation_action"] = action
    before["participant"] = frappe.session.user
    return S._save(
        task,
        "participation",
        before,
        "协作治疗师本人" + ("到场" if action == "join" else "结束参与"),
    )
