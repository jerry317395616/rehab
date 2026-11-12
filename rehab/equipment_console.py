"""Native-permission equipment catalogue; financial documents remain authoritative."""

import json
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta

import frappe
from frappe.utils import now_datetime

from rehab import charge_access as A
from rehab.assessment_rules import digest

RESOURCE = "Rehab Resource"
TYPE = "Rehab Equipment Type"
IDENTITY = ("equipment_vendor", "equipment_model", "equipment_serial", "equipment_identifier")
FIELDS = (
    "display_label",
    "resource_name",
    "equipment_category",
    "company",
    "department",
    "area",
    "portable",
    *IDENTITY,
    "equipment_responsible",
    "notes",
    "enabled",
    "asset",
)
EDIT = tuple(field for field in FIELDS if field not in ("enabled", "asset"))
ASSET_FIELDS = (
    "asset_name",
    "company",
    "item_code",
    "asset_category",
    "location",
    "custodian",
    "department",
    "status",
    "available_for_use_date",
    "disposal_date",
)
_transition = ContextVar("equipment_console_transition", default=None)


@contextmanager
def transition(action):
    token = _transition.set(action)
    try:
        yield
    finally:
        _transition.reset(token)


def explicit(user, doctype, right="read"):
    """For protected equipment records whose read hooks must not recurse."""
    if user == "Guest":
        return False
    if user == "Administrator":
        return True
    from frappe.permissions import AUTOMATIC_ROLES

    roles = set(frappe.get_roles(user)) - set(AUTOMATIC_ROLES)
    if roles:
        roles -= set(
            frappe.get_all(
                "Role", filters={"name": ["in", list(roles)], "disabled": 1}, pluck="name"
            )
        )
    return any(
        row.role in roles and not row.permlevel and row.get(right)
        for row in frappe.get_meta(doctype).permissions
    )


def scope_sql(doctype, user):
    return (
        A.ReadQuery()
        .get_query(
            table=doctype,
            fields=["name"],
            user=user,
            ignore_permissions=False,
            db_query_compat=True,
            limit=None,
        )
        .get_sql()
    )


def area_query(user=None):
    user = user or frappe.session.user
    if not explicit(user, "Rehab Treatment Area"):
        return "1=0"
    try:
        return (
            "company in ("
            + scope_sql("Company", user)
            + ") and department in ("
            + scope_sql("Medical Department", user)
            + ")"
        )
    except frappe.PermissionError:
        return "1=0"


def area_permission(doc, ptype=None, user=None, permission_type=None, **kwargs):
    from rehab import planning_masters

    user = user or frappe.session.user
    action = ptype or permission_type or "read"
    if action not in ("read", "select"):
        return planning_masters.permission(doc, action, user)
    from rehab.assessment_api import _visible_link

    return bool(
        explicit(user, doc.doctype)
        and _visible_link("Company", doc.company, user)
        and _visible_link("Medical Department", doc.department, user)
    )


def mutex():
    # The existing intake flow uses this same lock for physical identity claims.
    frappe.db.get_value("DocType", "Rehab Operations Workspace", "name", for_update=True)


def checked(name, right="read", lock=False):
    doc = A.checked(RESOURCE, name, right, lock)
    if doc.resource_type != "Equipment":
        A.fail("此记录不是设备。", frappe.PermissionError)
    return doc


def used(name):
    from rehab.therapy_resources import installed
    return bool(frappe.db.exists("Rehab Treatment Task", {"equipment": name}) or installed() and frappe.db.exists("Rehab Task Equipment", {"equipment":name,"parenttype":"Rehab Treatment Task"}))


def open_tasks(name):
    from rehab.therapy_resources import installed
    if installed():
        return bool(frappe.db.sql("select t.name from `tabRehab Treatment Task` t where t.status in ('Scheduled','Accepted') and (t.equipment=%s or exists(select 1 from `tabRehab Task Equipment` e where e.parent=t.name and e.parenttype='Rehab Treatment Task' and e.equipment=%s)) limit 1",(name,name)))
    return bool(
        frappe.db.sql(
            """select name from `tabRehab Treatment Task`
        where equipment=%s and status in ('Scheduled','Accepted') limit 1""",
            (name,),
        )
    )


def validate_device(doc, old):
    if doc.resource_type != "Equipment" or old and old.resource_type != "Equipment":
        A.fail("设备和治疗场地不能直接相互转换。")
    A.require(RESOURCE, "create" if doc.is_new() else "write", None if doc.is_new() else old)
    mutex()
    code = A.text(doc.display_label, empty=not doc.is_new())
    if old and old.display_label and code != old.display_label:
        A.fail("设备编号创建后保持不变。")
    doc.display_label = code
    doc.resource_name = A.text(doc.resource_name)
    if doc.get("equipment_category") and frappe.db.get_value(
        TYPE, doc.equipment_category, "disabled"
    ):
        if not old or doc.equipment_category != old.equipment_category:
            A.fail("请选择启用中的设备类型。")
    from rehab.operations_v13_store import RECORD, _writing

    locked_identity = bool(
        old
        and (
            old.enabled
            or old.asset
            or old.get("equipment_accepted_inspection")
            or used(old.name)
            or frappe.db.exists(RECORD, {"source_type": RESOURCE, "source_name": old.name})
        )
    )
    if (
        old
        and (old.asset or used(old.name))
        and (doc.company, doc.department) != (old.company, old.department)
    ):
        A.fail("已关联资产或产生治疗历史的设备，不能直接改写机构、医疗科室。")
    for field in IDENTITY:
        value = doc.get(field)
        if value is not None:
            doc.set(field, A.text(value, empty=True))
        if locked_identity and (doc.get(field) or "") != (old.get(field) or ""):
            A.fail("已有资产、验收或使用记录的设备，物理身份须保留历史，请通过专门流程办理。")
    for source, key in (
        ("display_label", "equipment_code_key"),
        ("equipment_serial", "equipment_serial_key"),
        ("equipment_identifier", "equipment_identifier_key"),
    ):
        value = doc.get(source)
        fingerprint = digest(value.casefold()) if value else None
        if fingerprint:
            conflicts = frappe.db.sql(
                f"select name from `tabRehab Resource` where `{key}`=%s and name!=%s limit 1 for update",
                (fingerprint, doc.name or ""),
            )
            registry_key = {
                "display_label": "device_code_key",
                "equipment_serial": "serial_key",
                "equipment_identifier": "device_identifier_key",
            }[source]
            conflicts += frappe.db.sql(
                f"select name from `tab{RECORD}` where `{registry_key}`=%s and coalesce(source_name,'')!=%s limit 1 lock in share mode",
                (fingerprint, doc.name or ""),
            )
            if conflicts:
                A.fail("设备编号、序列号或设备标识已被登记，请核对。")
        doc.set(key, fingerprint)
    if doc.is_new() and doc.enabled:
        A.fail("新建设备先登记为待启用，核对验收后再启用。")
    if old and bool(doc.enabled) != bool(old.enabled) and not (_transition.get() or _writing.get()):
        A.fail("设备启停须通过设备台账的受控操作办理。", frappe.PermissionError)
    if (doc.get("equipment_accepted_inspection") or "") != (
        (old.get("equipment_accepted_inspection") if old else None) or ""
    ) and _transition.get() != "activate":
        A.fail("验收来源不能直接改写。", frappe.PermissionError)


def can_bind(doc=None):
    meta = frappe.get_meta(RESOURCE)
    level = meta.get_field("asset").permlevel
    return bool(
        A.can(RESOURCE, "write", doc)
        and A.can("Asset", "read")
        and "asset" in A.fields(RESOURCE, ["asset"])
        and (
            frappe.session.user == "Administrator"
            or any(
                row.role in A.roles() and row.permlevel == level and row.write
                for row in meta.permissions
            )
        )
    )


def health(doc):
    from rehab.equipment_availability import availability

    now = now_datetime()
    try:
        status = availability(doc, now, now + timedelta(minutes=30))
        return {
            "state": "normal" if status["available"] else "restricted",
            "reasons": status["reasons"],
        }
    except frappe.ValidationError, ValueError, TypeError:
        frappe.clear_messages()
        return {"state": "unknown", "reasons": ["设备状态来源需要核验。"]}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_options():
    A.require(RESOURCE, "read")
    return A.no_store(
        {
            "can_create": A.can(RESOURCE, "create"),
            "read_fields": A.fields(RESOURCE, FIELDS),
            "write_fields": A.fields(RESOURCE, EDIT, "write"),
            "can_read_types": A.can(TYPE, "read"),
            "can_create_types": A.can(TYPE, "create"),
            "can_bind": can_bind(),
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_devices(
    current=1,
    page_size=20,
    keyword="",
    company=None,
    department=None,
    equipment_category=None,
    enabled=None,
):
    A.require(RESOURCE, "read")
    readable = A.fields(RESOURCE, FIELDS)
    filters = {"resource_type": "Equipment"}
    for field, value in (
        ("company", company),
        ("department", department),
        ("equipment_category", equipment_category),
    ):
        if value:
            if field not in readable:
                A.fail("没有筛选字段权限。", frappe.PermissionError)
            filters[field] = A.text(value)
    if enabled not in (None, ""):
        if "enabled" not in readable:
            A.fail("没有状态字段权限。", frappe.PermissionError)
        filters["enabled"] = A.integer(enabled, 0, 1)
    criteria = {"filters": filters}
    if keyword:
        criteria["or_filters"] = {
            field: ["like", A.like(keyword)]
            for field in ("name", "display_label", "resource_name")
            if field == "name" or field in readable
        }
    rows = A.query(
        RESOURCE,
        fields=["name", "modified", *readable],
        order_by="modified desc,name",
        offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size),
        limit=A.integer(page_size),
        **criteria,
    )
    for row in rows:
        doc = frappe.get_doc(RESOURCE, row.name)
        row.update(
            can_edit=A.can(RESOURCE, "write", doc),
            edit_blocked=open_tasks(row.name),
            health=health(doc),
        )
    total = A.query(
        RESOURCE, fields=[{"COUNT": "name", "as": "total"}], order_by=None, limit=1, **criteria
    )
    return A.no_store({"data": rows, "total": int(total[0].total) if total else 0, "success": True})


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_device(name):
    doc = checked(name)
    readable = A.fields(RESOURCE, FIELDS)
    writable = A.can(RESOURCE, "write", doc)
    return A.no_store(
        {
            "device": {field: doc.get(field) for field in ["name", "modified", *readable]},
            "read_fields": readable,
            "write_fields": A.fields(RESOURCE, EDIT, "write") if writable else [],
            "can_edit": writable,
            "edit_blocked": open_tasks(doc.name),
            "health": health(doc),
            "can_bind": can_bind(doc) and not doc.asset and not used(doc.name),
            "can_change_state": writable and "enabled" in A.fields(RESOURCE, ["enabled"], "write"),
            "can_read_inspections": A.can("Rehab Equipment Inspection", "read"),
            "can_read_events": A.can("Rehab Equipment Event", "read"),
            "can_read_plans": A.can("Rehab Equipment Plan", "read"),
            "identity_locked": bool(
                doc.enabled
                or doc.asset
                or doc.get("equipment_accepted_inspection")
                or used(doc.name)
                or frappe.db.exists(
                    "Rehab Operations Workspace", {"source_type": RESOURCE, "source_name": doc.name}
                )
            ),
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_options(field, keyword="", company=None, department=None):
    if not (A.can(RESOURCE, "read") or A.can(RESOURCE, "create")):
        A.fail("没有设备台账权限。", frappe.PermissionError)
    mapping = {
        "company": "Company",
        "department": "Medical Department",
        "equipment_category": TYPE,
        "area": "Rehab Treatment Area",
        "equipment_responsible": "User",
    }
    if field not in mapping or field not in A.fields(RESOURCE, EDIT):
        A.fail("没有选项字段权限。", frappe.PermissionError)
    result = A.link_options(mapping[field], keyword, RESOURCE, field)
    if field == "equipment_category":
        labels = {}
        if A.can(TYPE, "read"):
            labels = {
                row.name: row.equipment_type_name
                for row in A.query(
                    TYPE,
                    fields=["name", "equipment_type_name"],
                    filters={"disabled": 0},
                    limit=None,
                )
            }
        result = [
            {**row, "label": labels.get(row["value"], row["label"])}
            for row in result
            if not frappe.db.get_value(TYPE, row["value"], "disabled")
        ]
    if field == "area":
        result = [
            row
            for row in result
            if (
                lambda area: (
                    area.enabled and area.company == company and area.department == department
                )
            )(frappe.get_doc(mapping[field], row["value"]))
        ]
    if field == "equipment_responsible":
        result = [row for row in result if frappe.db.get_value("User", row["value"], "enabled")]
    return A.no_store(result)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_device(data):
    data = A.payload(data, {"name", "modified", "values"})
    A.require(RESOURCE, "write" if data.get("name") else "create")
    mutex()
    if data.get("name"):
        doc = checked(data["name"], "write", True)
        A.version(doc, data.get("modified"))
    else:
        A.require(RESOURCE, "create")
        doc = frappe.new_doc(RESOURCE)
        doc.resource_type = "Equipment"
        doc.enabled = 0
    values = A.payload(data.get("values"), A.fields(RESOURCE, EDIT, "write"))
    links = {
        "company": "Company",
        "department": "Medical Department",
        "equipment_category": TYPE,
        "area": "Rehab Treatment Area",
        "equipment_responsible": "User",
    }
    for field, doctype in links.items():
        if values.get(field):
            A.validate_link(doctype, values[field], RESOURCE, field)
    if "portable" in values:
        values["portable"] = A.switch(values["portable"])
    if "notes" in values:
        values["notes"] = A.text(values["notes"], 2000, empty=True)
    if doc.is_new() and not all(
        values.get(field)
        for field in (
            "display_label",
            "resource_name",
            "company",
            "department",
            "equipment_category",
        )
    ):
        A.fail("请填写编号、名称、设备类型、机构和医疗科室。")
    doc.update(values)
    doc.save()
    A.audit(doc, "维护设备台账")
    from rehab.equipment_api import event

    event(doc, "维护设备台账")
    return A.no_store({"name": doc.name, "modified": str(doc.modified)})


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_types(current=1, page_size=20, keyword=""):
    A.require(TYPE, "read")
    fields = A.fields(TYPE, ["equipment_type_name", "description", "disabled"])
    criteria = (
        {
            "or_filters": {
                field: ["like", A.like(keyword)]
                for field in ["name", *fields]
                if field != "disabled"
            }
        }
        if keyword
        else {}
    )
    rows = A.query(
        TYPE,
        fields=["name", "modified", *fields],
        order_by="name",
        offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size),
        limit=A.integer(page_size),
        **criteria,
    )
    for row in rows:
        row["can_edit"] = A.can(TYPE, "write", frappe.get_lazy_doc(TYPE, row.name))
    count = A.query(
        TYPE, fields=[{"COUNT": "name", "as": "total"}], order_by=None, limit=1, **criteria
    )
    return A.no_store(
        {
            "data": rows,
            "total": int(count[0].total) if count else 0,
            "success": True,
            "can_create": A.can(TYPE, "create"),
            "read_fields": fields,
            "write_fields": A.fields(TYPE, fields, "write"),
        }
    )


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_type(data):
    data = A.payload(data, {"name", "modified", "values"})
    if data.get("name"):
        doc = A.checked(TYPE, data["name"], "write", True)
        A.version(doc, data.get("modified"))
    else:
        A.require(TYPE, "create")
        doc = frappe.new_doc(TYPE)
    values = A.payload(
        data.get("values"),
        A.fields(TYPE, ["equipment_type_name", "description", "disabled"], "write"),
    )
    if "disabled" in values:
        values["disabled"] = A.switch(values["disabled"])
    if "equipment_type_name" in values:
        values["equipment_type_name"] = A.text(values["equipment_type_name"])
    if "description" in values:
        values["description"] = A.text(values["description"], 2000, empty=True)
    doc.update(values)
    doc.save()
    A.audit(doc, "维护设备类型")
    return A.no_store({"name": doc.name})


def asset_for(doc):
    if "asset" not in A.fields(RESOURCE, ["asset"]) or not doc.asset:
        A.fail("没有可读取的关联资产。", frappe.PermissionError)
    return A.checked("Asset", doc.asset)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_assets(name, keyword=""):
    doc = checked(name, "write")
    if not can_bind(doc) or doc.asset or used(doc.name):
        A.fail("当前记录不能关联资产。", frappe.PermissionError)
    labels = A.fields("Asset", ["asset_name"])
    rows = A.query(
        "Asset",
        fields=["name", *labels],
        filters={
            "company": doc.company,
            "docstatus": 1,
            "disposal_date": ["is", "not set"],
            "status": ["in", ["Submitted", "Partially Depreciated", "Fully Depreciated"]],
        },
        or_filters={field: ["like", A.like(keyword)] for field in ["name", *labels]},
        order_by="name",
        limit=30,
    )
    assigned = (
        set(
            frappe.get_all(
                RESOURCE, filters={"asset": ["in", [r.name for r in rows]]}, pluck="asset"
            )
        )
        if rows
        else set()
    )
    return A.no_store(
        [
            dict(value=r.name, label=f"{r.get('asset_name') or r.name} ({r.name})")
            for r in rows
            if r.name not in assigned
        ]
    )


@frappe.whitelist(allow_guest=True, methods=["POST"])
def bind_asset(data):
    data = A.payload(data, {"name", "modified", "asset", "confirm_code"})
    A.require(RESOURCE, "write")
    mutex()
    doc = checked(data.get("name"), "write", True)
    A.version(doc, data.get("modified"))
    if not can_bind(doc) or doc.asset or used(doc.name):
        A.fail("仅无历史使用记录、尚未关联资产的设备可以建立资产关联。", frappe.PermissionError)
    if not doc.display_label or data.get("confirm_code") != doc.display_label:
        A.fail("请核对并输入设备编号。")
    asset = A.checked("Asset", data.get("asset"), lock=True)
    if (
        asset.company != doc.company
        or asset.docstatus != 1
        or asset.disposal_date
        or asset.status not in ("Submitted", "Partially Depreciated", "Fully Depreciated")
    ):
        A.fail("请选择同机构、已提交且可用的原生资产。")
    if frappe.db.exists(RESOURCE, {"asset": asset.name}):
        A.fail("此资产已经关联设备。")
    from rehab.equipment_rules import equipment_operation
    from rehab.equipment_api import event

    with equipment_operation("bind"):
        doc.asset = asset.name
        doc.save()
    A.audit(doc, "关联原生资产")
    event(doc, "关联原生资产")
    return A.no_store({"name": doc.name})


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_asset(name):
    asset = asset_for(checked(name))
    fields = A.fields("Asset", ASSET_FIELDS)
    return A.no_store(
        {
            "asset": {f: asset.get(f) for f in ["name", *fields]},
            "read_fields": fields,
            "can_read_repairs": A.can("Asset Repair", "read"),
            "can_read_maintenance": A.can("Asset Maintenance Log", "read"),
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_records(name, kind, current=1, page_size=10):
    doc = checked(name)
    mapping = {
        "inspection": (
            "Rehab Equipment Inspection",
            "resource",
            doc.name,
            ("performed_at", "result", "performed_by", "notes"),
        ),
        "event": (
            "Rehab Equipment Event",
            "resource",
            doc.name,
            ("action", "event_time", "actor", "reason"),
        ),
        "repair": (
            "Asset Repair",
            "asset",
            None,
            ("failure_date", "completion_date", "repair_status"),
        ),
        "maintenance": (
            "Asset Maintenance Log",
            "asset_name",
            None,
            ("due_date", "completion_date", "maintenance_status", "maintenance_type"),
        ),
    }
    if kind not in mapping:
        A.fail("记录类别无效。")
    doctype, field, value, names = mapping[kind]
    if value is None:
        value = asset_for(doc).name
    A.require(doctype, "read")
    fields = A.fields(doctype, names)
    filters = {field: value}
    rows = A.query(
        doctype,
        fields=["name", *fields],
        filters=filters,
        order_by="creation desc,name",
        offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size),
        limit=A.integer(page_size),
    )
    total = A.query(
        doctype, fields=[{"COUNT": "name", "as": "total"}], filters=filters, limit=1, order_by=None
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
def search_inspections(name):
    doc = checked(name, "write")
    doctype = "Rehab Equipment Inspection"
    A.require(doctype, "read")
    if not {"performed_at", "result"} <= set(A.fields(doctype, ["performed_at", "result"])):
        A.fail("没有验收时间字段权限。", frappe.PermissionError)
    rows = A.query(
        doctype,
        fields=["name", "performed_at"],
        filters={
            "resource": doc.name,
            "company": doc.company,
            "result": "Passed",
            "performed_at": ["<=", now_datetime()],
        },
        order_by="performed_at desc",
        limit=30,
    )
    return A.no_store([dict(value=r.name, label=f"{r.name} · {r.performed_at}") for r in rows])


@frappe.whitelist(allow_guest=True, methods=["POST"])
def change_state(data):
    data = A.payload(data, {"name", "modified", "enabled", "confirm_code", "reason", "inspection"})
    A.require(RESOURCE, "write")
    if "enabled" not in A.fields(RESOURCE, ["enabled"], "write"):
        A.fail("没有设备启停字段权限。", frappe.PermissionError)
    mutex()
    doc = checked(data.get("name"), "write", True)
    A.version(doc, data.get("modified"))
    enabled = A.switch(data.get("enabled"))
    reason = A.text(data.get("reason"), 1000)
    if not doc.display_label or data.get("confirm_code") != doc.display_label:
        A.fail("请核对并输入设备编号。")
    if bool(doc.enabled) == bool(enabled):
        A.fail("设备状态已经变化，请刷新。")
    from rehab import operations_v13_store as S
    from rehab.equipment_api import event
    from rehab.operations_v13_equipment import active_execution

    if open_tasks(doc.name) or active_execution(doc):
        A.fail("设备仍有未关闭任务、执行或采集，请先处理后操作。")
    intake = None
    if enabled:
        if not doc.equipment_category or frappe.db.get_value(
            TYPE, doc.equipment_category, "disabled"
        ):
            A.fail("请先设置启用的设备类型。")
        inspection = A.checked("Rehab Equipment Inspection", data.get("inspection"), lock=True)
        required = {"resource", "company", "result", "performed_at", "content_digest"}
        if not required <= set(A.fields(inspection.doctype, required)):
            A.fail("缺少核验验收来源的字段权限。", frappe.PermissionError)
        from rehab.equipment_rules import record_digest, answers, checklist
        from rehab.assessment_rules import digest
        from frappe.utils import get_datetime

        if (
            inspection.resource != doc.name
            or inspection.company != doc.company
            or inspection.result != "Passed"
            or get_datetime(inspection.performed_at) > now_datetime()
            or record_digest(inspection) != inspection.content_digest
        ):
            A.fail("须选择同一设备、摘要完整且已完成的合格巡检。")
        try:
            schema = checklist(json.loads(inspection.schema_snapshot))
            _, result = answers(schema, json.loads(inspection.answers_json))
        except ValueError, TypeError:
            A.fail("验收检查项或结果不完整。")
        if digest(schema) != inspection.schema_digest or result != "Passed":
            A.fail("验收检查项或结果不完整。")
        plan = frappe.get_doc("Rehab Equipment Plan", inspection.inspection_plan, for_update=True)
        if (
            plan.status != "Active"
            or plan.resource != doc.name
            or plan.company != doc.company
            or plan.schema_digest != inspection.schema_digest
        ):
            A.fail("验收来源的巡检计划已停用、归属或版本不一致，请重新核验。")
        # Read protected lifecycle evidence internally; never expose its body.
        records = frappe.get_all(
            S.RECORD,
            filters={
                "source_type": RESOURCE,
                "source_name": doc.name,
                "kind": ["in", ["Intake", "Retirement"]],
            },
            pluck="name",
        )
        for name in records:
            record = frappe.get_doc(S.RECORD, name, for_update=True)
            evidence = S.value(record)
            if record.status == "Retired":
                A.fail("已报废设备不能重新启用。")
            if record.kind == "Intake" and record.status == "Awaiting Activation":
                if (
                    not doc.asset
                    or record.company != doc.company
                    or record.department != doc.department
                    or any(
                        (doc.get(field) or "") != (evidence.get(key) or "")
                        for field, key in (
                            ("display_label", "code"),
                            ("asset", "asset"),
                            ("equipment_serial", "serial"),
                            ("equipment_identifier", "identifier"),
                            ("equipment_vendor", "vendor"),
                            ("equipment_model", "model"),
                        )
                    )
                ):
                    A.fail("原入库记录与设备、资产归属不一致。")
                intake = record
        doc.enabled = 1
        from rehab.equipment_availability import availability

        now = now_datetime()
        status = availability(doc, now, now + timedelta(minutes=30), lock=True)
        if not status["available"]:
            A.fail("当前不能启用：" + "；".join(status["reasons"]))
        doc.equipment_accepted_inspection = inspection.name
    else:
        doc.enabled = 0
    from contextlib import nullcontext

    with (
        transition("activate" if enabled else "disable"),
        S.controlled() if intake else nullcontext(),
    ):
        doc.save()
    if intake:
        S.update(
            intake, "Active", dict(S.value(intake), inspection=inspection.name), "验收启用", reason
        )
    action = "验收启用" if enabled else "停用设备"
    event(doc, action, reason)
    A.audit(doc, action, reason)
    return A.no_store({"name": doc.name})
