"""Scoped equipment inspection actions; archived records remain immutable."""

import json
from contextlib import contextmanager
from contextvars import ContextVar

import frappe
from frappe.utils import getdate, now_datetime, today, get_system_timezone

from rehab import charge_access as A, equipment_console as C
from rehab.assessment_rules import digest
from rehab.equipment_availability import plan_due
from rehab.equipment_rules import checklist, record_digest, answers, DEFAULT_CHECKLIST
from rehab.screening_api import atomic

PLAN = "Rehab Equipment Plan"
INSPECTION = "Rehab Equipment Inspection"
HOLD = "Rehab Equipment Hold"
PLAN_FIELDS = (
    "resource",
    "company",
    "plan_title",
    "status",
    "first_due",
    "interval_days",
    "assigned_to",
    "reference",
    "created_at",
    "supersedes_plan",
)
INSPECTION_FIELDS = (
    "resource",
    "company",
    "inspection_plan",
    "performed_at",
    "performed_by",
    "result",
    "notes",
)
HOLD_FIELDS = (
    "resource",
    "company",
    "hold_type",
    "status",
    "starts_at",
    "reason",
    "inspection",
    "released_at",
    "resolution",
    "resolution_reference",
)
_action = ContextVar("equipment_inspection_console", default=None)


def in_console():
    return _action.get() is not None


def supersedes():
    return (_action.get() or {}).get("supersedes")


@contextmanager
def controlled(action, source=None):
    token = _action.set({"action": action, "supersedes": source})
    try:
        yield
    finally:
        _action.reset(token)


def can_write(doctype, doc):
    # The public document hook intentionally denies generic writes. A controlled
    # action still needs an explicit native write grant and its owner constraint;
    # callers establish native read/User Permission scope before using this helper.
    if not A.can(doctype, "write"):
        return False
    return frappe.session.user == "Administrator" or any(
        row.role in A.roles()
        and not row.permlevel
        and row.write
        and (not row.if_owner or doc.owner == frappe.session.user)
        for row in frappe.get_meta(doctype).permissions
    )


def required_fields(doctype, fields):
    if not set(fields) <= set(A.fields(doctype, fields)):
        A.fail("缺少办理操作所需的来源字段读取权限。", frappe.PermissionError)


def validate_assignee(user, device):
    from rehab.assessment_api import _visible_link

    staff = frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True)
    if not staff or not staff.enabled or staff.user_type != "System User":
        A.fail("巡检责任人须为已启用的系统账号。")
    for doctype, right in ((PLAN, "read"), (INSPECTION, "read"), (INSPECTION, "create")):
        if not C.explicit(user, doctype, right) or not frappe.has_permission(
            doctype, right, user=user
        ):
            A.fail("责任人缺少巡检计划读取或巡检记录创建权限。", frappe.PermissionError)
    if not _visible_link(C.RESOURCE, device.name, user) or not _visible_link(
        "Company", device.company, user
    ):
        A.fail("责任人的设备或机构范围不匹配。", frappe.PermissionError)


def retirement_guard(plan):
    if plan.status != "Active":
        A.fail("巡检计划已停用。")
    if getdate(plan_due(plan, lock=True)) <= getdate(today()):
        A.fail("计划已到应检截止时间，请先完成合格巡检，不能通过停用或换版清除限制。")


def resource(name, lock=False):
    device = C.checked(name, lock=lock)
    if lock and frappe.db.exists(
        "Rehab Operations Workspace",
        {"kind": "Retirement", "source_type": C.RESOURCE, "source_name": name, "status": "Retired"},
    ):
        A.fail("已报废设备不能建立计划或执行巡检。")
    return device


def scoped(doctype, name, lock=False):
    original = A.checked(doctype, name)
    device = resource(original.resource, lock)
    doc = A.checked(doctype, name, lock=lock)
    if doc.resource != device.name or doc.company != device.company:
        A.fail("记录与设备归属不一致。")
    return doc, device


def plan_schema(plan):
    try:
        schema = checklist(json.loads(plan.schema_json))
    except ValueError, TypeError:
        A.fail("巡检清单格式不完整，请核对原计划。")
    if digest(schema) != plan.schema_digest:
        A.fail("巡检清单版本摘要不一致。")
    return schema


def inspect_allowed(plan):
    return bool(
        A.can(INSPECTION, "create")
        and A.can(INSPECTION, "read")
        and plan.status == "Active"
        and (plan.assigned_to == frappe.session.user or can_write(PLAN, plan))
    )


def plan_public(plan):
    fields = A.fields(PLAN, PLAN_FIELDS)
    result = {field: plan.get(field) for field in ("name", "modified", *fields)}
    result["modified"] = str(plan.modified)
    result.update(can_manage=can_write(PLAN, plan), can_inspect=inspect_allowed(plan))
    if A.can(INSPECTION, "read") and "performed_at" in A.fields(INSPECTION, ["performed_at"]):
        latest = frappe.get_all(
            INSPECTION,
            filters={
                "inspection_plan": plan.name,
                "result": "Passed",
                "performed_at": ["<=", now_datetime()],
            },
            fields=["name", "performed_at"],
            order_by="performed_at desc,name desc",
            limit_page_length=1,
        )
        if latest and A.query(
            INSPECTION, fields=["name"], filters={"name": latest[0].name}, limit=1
        ):
            result["last_passed_at"] = str(latest[0].performed_at)
    if {"first_due", "interval_days", "status"} <= set(fields):
        try:
            plan_schema(plan)
            due = getdate(plan_due(plan))
            result.update(
                next_due=str(due),
                due_state="overdue"
                if due < getdate(today())
                else "today"
                if due == getdate(today())
                else "future",
            )
        except frappe.ValidationError, ValueError, TypeError:
            frappe.clear_messages()
            result.update(next_due=None, due_state="unknown", can_inspect=False)
    return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_options():
    A.require(C.RESOURCE, "read")
    return A.no_store(
        {
            "can_read_plans": A.can(PLAN, "read"),
            "can_create_plans": A.can(PLAN, "create"),
            "can_read_inspections": A.can(INSPECTION, "read"),
            "can_create_inspections": A.can(INSPECTION, "create"),
            "can_read_holds": A.can(HOLD, "read"),
            "plan_fields": A.fields(PLAN, PLAN_FIELDS),
            "now": str(now_datetime()),
            "timezone": get_system_timezone(),
            "user": frappe.session.user,
            "default_checklist": DEFAULT_CHECKLIST,
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_devices(keyword=""):
    A.require(C.RESOURCE, "read")
    fields = A.fields(C.RESOURCE, ["resource_name", "display_label"])
    rows = A.query(
        C.RESOURCE,
        fields=["name", *fields],
        filters={"resource_type": "Equipment"},
        or_filters={f: ["like", A.like(keyword)] for f in ("name", *fields)},
        order_by="name",
        limit=30,
    )
    return A.no_store(
        [
            dict(
                value=r.name,
                label=" · ".join(
                    str(r.get(f)) for f in ("display_label", "resource_name", "name") if r.get(f)
                ),
            )
            for r in rows
        ]
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_assignees(device, keyword=""):
    parent = resource(device)
    A.require(PLAN, "create")
    choices = A.link_options("User", keyword, PLAN, "assigned_to")
    result = []
    for row in choices:
        try:
            validate_assignee(row["value"], parent)
            result.append({**row, "label": f"{row.get('label') or row['value']} ({row['value']})"})
        except frappe.PermissionError:
            frappe.clear_messages()
        except frappe.ValidationError:
            frappe.clear_messages()
    return A.no_store(result)


def filters_for(doctype, fields, device=None, company=None, department=None, keyword=""):
    filters = {}
    if device:
        C.checked(device)
        filters["resource"] = device
    if company:
        if "company" not in fields:
            A.fail("没有机构筛选字段权限。", frappe.PermissionError)
        filters["company"] = A.text(company)
    if department:
        required_fields(C.RESOURCE, ["department"])
        names = A.query(
            C.RESOURCE,
            fields=["name"],
            filters={"resource_type": "Equipment", "department": A.text(department)},
            limit=None,
        )
        filters["resource"] = [
            "in",
            [r.name for r in names if not device or r.name == device] or [""],
        ]
    return filters


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_plans(
    device=None, company=None, department=None, keyword="", view="all", current=1, page_size=20
):
    A.require(PLAN, "read")
    A.require(C.RESOURCE, "read")
    fields = A.fields(PLAN, PLAN_FIELDS)
    filters = filters_for(PLAN, fields, device, company, department)
    if view not in ("all", "mine", "today", "overdue", "retired"):
        A.fail("计划筛选条件无效。")
    if view == "retired":
        filters["status"] = "Retired"
    elif view != "all":
        filters["status"] = "Active"
    if view == "mine":
        filters["assigned_to"] = frappe.session.user
    rows = A.query(
        PLAN,
        fields=["name"],
        filters=filters,
        or_filters={
            f: ["like", A.like(keyword)]
            for f in ("name", "plan_title")
            if f == "name" or f in fields
        }
        if keyword
        else None,
        order_by="creation desc,name",
        limit=2001,
    )
    if len(rows) > 2000:
        A.fail("计划超过 2000 条，请按机构、科室或设备缩小范围。")
    values = [plan_public(frappe.get_doc(PLAN, r.name)) for r in rows]
    if view in ("today", "overdue", "mine"):
        values = [
            r
            for r in values
            if r.get("due_state") in (("today", "overdue") if view == "mine" else (view,))
        ]
    start = (A.integer(current, 1, 1000000) - 1) * A.integer(page_size)
    return A.no_store(
        {
            "data": values[start : start + A.integer(page_size)],
            "total": len(values),
            "success": True,
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_plan(name):
    plan, device = scoped(PLAN, name)
    required_fields(
        PLAN,
        [
            "resource",
            "company",
            "status",
            "assigned_to",
            "schema_json",
            "schema_digest",
            "created_at",
        ],
    )
    return A.no_store(
        {
            "plan": plan_public(plan),
            "schema": plan_schema(plan),
            "device": device.name,
            "can_inspect": inspect_allowed(plan),
            "can_manage": can_write(PLAN, plan),
            "now": str(now_datetime()),
            "timezone": get_system_timezone(),
        }
    )


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic
def create_plan(data):
    data = A.payload(
        data,
        {
            "device",
            "plan_title",
            "first_due",
            "interval_days",
            "assigned_to",
            "checklist",
            "reference",
            "replace",
            "modified",
            "reason",
        },
    )
    A.require(PLAN, "create")
    A.require(PLAN, "read")
    required_fields(
        PLAN,
        [
            "resource",
            "company",
            "plan_title",
            "first_due",
            "interval_days",
            "assigned_to",
            "schema_json",
            "reference",
        ],
    )
    parent = resource(data.get("device"), True)
    A.text(data.get("first_due"))
    A.validate_link("User", data.get("assigned_to"), PLAN, "assigned_to")
    old = None
    if data.get("replace"):
        old, _ = scoped(PLAN, data["replace"], True)
        if old.resource != parent.name or not can_write(PLAN, old):
            A.fail("没有替换原计划的权限。", frappe.PermissionError)
        A.version(old, data.get("modified"))
        retirement_guard(old)
        A.text(data.get("reason"), 2000)
    from rehab import equipment_api as E

    with controlled("create", old.name if old else None):
        result = E.create_plan(
            parent.name,
            data.get("plan_title"),
            data.get("first_due"),
            data.get("interval_days"),
            data.get("assigned_to"),
            data.get("checklist"),
            data.get("reference"),
        )
    # A responsibility assignment must not create a plan the assignee cannot read.
    from rehab.assessment_api import _visible_link

    if not _visible_link(PLAN, result["name"], data["assigned_to"]):
        A.fail("责任人无法读取新计划，请核对用户权限范围。", frappe.PermissionError)
    if old:
        with controlled("retire"):
            E.retire_plan(old.name, str(old.modified), A.text(data.get("reason"), 2000))
    return A.no_store({"name": result["name"]})


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic
def retire_plan(data):
    data = A.payload(data, {"name", "modified", "reason"})
    doc, _ = scoped(PLAN, data.get("name"), True)
    if not can_write(PLAN, doc):
        A.fail("没有计划停用权限。", frappe.PermissionError)
    from rehab import equipment_api as E

    with controlled("retire"):
        E.retire_plan(doc.name, data.get("modified"), A.text(data.get("reason"), 2000))
    return A.no_store({"name": doc.name})


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic
def inspect(data):
    data = A.payload(data, {"plan", "modified", "answers", "notes", "performed_at", "request_id"})
    A.require(INSPECTION, "create")
    A.require(INSPECTION, "read")
    plan, _ = scoped(PLAN, data.get("plan"), True)
    if plan.assigned_to != frappe.session.user and not can_write(PLAN, plan):
        A.fail("只能执行本人负责或有管理权限的巡检计划。", frappe.PermissionError)
    required_fields(
        PLAN, ["resource", "company", "schema_json", "schema_digest", "assigned_to", "status"]
    )
    required_fields(
        INSPECTION,
        [*INSPECTION_FIELDS, "schema_snapshot", "schema_digest", "answers_json", "content_digest"],
    )
    A.version(plan, data.get("modified"))
    plan_schema(plan)
    from rehab import equipment_api as E

    with controlled("inspect"):
        result = E.inspect(
            plan.name,
            data.get("answers"),
            data.get("notes") or "",
            data.get("performed_at") or None,
            data.get("request_id"),
        )
    return A.no_store(
        {
            "name": result["inspection"]["name"],
            "result": result["inspection"]["result"],
            "hold_created": bool(result.get("hold")),
            "reused": result.get("reused", False),
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_inspections(
    device=None, company=None, department=None, keyword="", result=None, current=1, page_size=20
):
    A.require(INSPECTION, "read")
    A.require(C.RESOURCE, "read")
    fields = A.fields(INSPECTION, INSPECTION_FIELDS)
    filters = filters_for(INSPECTION, fields, device, company, department)
    if result:
        if result not in ("Passed", "Failed"):
            A.fail("巡检结果无效。")
        required_fields(INSPECTION, ["result"])
        filters["result"] = result
    criteria = {"or_filters": {"name": ["like", A.like(keyword)]}} if keyword else {}
    rows = A.query(
        INSPECTION,
        fields=["name", *fields],
        filters=filters,
        **criteria,
        order_by="creation desc,name",
        offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size),
        limit=A.integer(page_size),
    )
    total = A.query(
        INSPECTION,
        fields=[{"COUNT": "name", "as": "total"}],
        filters=filters,
        **criteria,
        order_by=None,
        limit=1,
    )
    return A.no_store(
        {
            "data": rows,
            "total": int(total[0].total) if total else 0,
            "success": True,
            "read_fields": fields,
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_inspection(name):
    doc, _ = scoped(INSPECTION, name)
    required_fields(
        INSPECTION,
        [*INSPECTION_FIELDS, "schema_snapshot", "schema_digest", "answers_json", "content_digest"],
    )
    if record_digest(doc) != doc.content_digest:
        A.fail("巡检记录摘要不一致。")
    schema = checklist(json.loads(doc.schema_snapshot))
    values, result = answers(schema, json.loads(doc.answers_json))
    if digest(schema) != doc.schema_digest or result != doc.result:
        A.fail("巡检内容或结论不一致。")
    return A.no_store(
        {
            "inspection": {f: doc.get(f) for f in ("name", *INSPECTION_FIELDS)},
            "schema": schema,
            "answers": values,
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_holds(device=None, current=1, page_size=20):
    A.require(HOLD, "read")
    A.require(C.RESOURCE, "read")
    fields = A.fields(HOLD, HOLD_FIELDS)
    filters = {"hold_type": "Inspection"}
    if device:
        C.checked(device)
        filters["resource"] = device
    rows = A.query(
        HOLD,
        fields=["name", "modified", *fields],
        filters=filters,
        order_by="creation desc,name",
        offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size),
        limit=A.integer(page_size),
    )
    for row in rows:
        row.modified = str(row.modified)
        row.can_release = (
            can_write(HOLD, frappe.get_doc(HOLD, row.name)) and row.get("status") == "Open"
        )
    total = A.query(
        HOLD, fields=[{"COUNT": "name", "as": "total"}], filters=filters, order_by=None, limit=1
    )
    return A.no_store(
        {
            "data": rows,
            "total": int(total[0].total) if total else 0,
            "success": True,
            "read_fields": fields,
        }
    )


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic
def release_hold(data):
    data = A.payload(data, {"name", "modified", "resolution", "reference"})
    doc, _ = scoped(HOLD, data.get("name"), True)
    if doc.hold_type != "Inspection" or not can_write(HOLD, doc):
        A.fail("没有巡检异常复核权限。", frappe.PermissionError)
    required_fields(HOLD, HOLD_FIELDS)
    from rehab import equipment_api as E

    with controlled("release"):
        E.close_hold(
            doc.name,
            data.get("modified"),
            A.text(data.get("resolution"), 2000),
            A.text(data.get("reference"), 2000),
        )
    return A.no_store({"name": doc.name})
