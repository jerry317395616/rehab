"""Treatment-owned execution catalogue. Native DocPerm remains the authority."""

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
from uuid import uuid4

import frappe
from frappe.utils import cint

from rehab import charge_access as A, project_availability
from rehab import therapy_properties as P
from rehab import therapy_resource_rules as R
from rehab import therapy_definition as D
from rehab.booking_install import SETTINGS as BOOKING_SETTINGS

TYPE = "Therapy Type"
DURATION_RANGE = ("rehab_duration_min", "rehab_duration_max")
ORDER_TABLE = "Rehab Therapy Order Item"
DEPT_TABLE = "Rehab Therapy Department"
EQUIPMENT_TABLE = "Rehab Therapy Equipment Type"
SCALARS = (
    "rehab_default_order_item",
    "rehab_treatment_code",
    "rehab_display_label",
    "rehab_category",
    "default_duration",
    *DURATION_RANGE,
    "description",
    "rehab_requires_therapist",
    "rehab_requires_equipment",
    "rehab_gap_minutes",
    "rehab_catalog_disabled",
    *P.FIELDS,
    *R.FIELDS,
    *D.FIELDS,
)
TABLES = {
    "rehab_order_items": (ORDER_TABLE, "order_item", "Rehab Order Item"),
    "rehab_departments": (DEPT_TABLE, "department", "Medical Department"),
    "rehab_equipment_types": (EQUIPMENT_TABLE, "equipment_type", "Rehab Equipment Type"),
}
FIELDS = (*SCALARS, *TABLES)
RULES = (
    "rehab_requires_therapist",
    "rehab_requires_equipment",
    "rehab_gap_minutes",
    "rehab_departments",
    "rehab_equipment_types",
    *P.RULES,
    *R.FIELDS,
)
_writing = ContextVar("rehab_therapy_catalog_write", default=False)


@contextmanager
def writing():
    token = _writing.set(True)
    try:
        yield
    finally:
        _writing.reset(token)


def is_writing():
    return _writing.get()


def members(doc, field):
    columns = (
        ("company", "department", "is_default")
        if field == "rehab_departments"
        else ("equipment_type", "quantity") if field == "rehab_equipment_types" else (TABLES[field][1],)
    )
    return [tuple(row.get(key) or "" for key in columns) for row in doc.get(field) or []]


def changed(doc, old, field):
    if field in TABLES:
        return members(doc, field) != members(old, field)
    return str(doc.get(field) or "") != str(old.get(field) or "")


def source_visible(doctype, name):
    return bool(
        A.can(doctype, "read")
        and A.query(doctype, fields=["name"], filters={"name": name}, limit=1)
    )


def check_source(doctype, name, child, field):
    if not (A.can(doctype, "read") or A.can(doctype, "select")):
        A.fail("缺少关联资料的读取或选择权限。", frappe.PermissionError)
    A.validate_link(doctype, name, child, field)


def fixed_rules(doc):
    return [tuple(str(r.get(k) or "") for k in (
        "company", "department", "weekday", "starts_at", "ends_at", "valid_from",
        "valid_to", "assigned_to", "room", "enabled"
    )) for r in doc.get("rehab_fixed_slots") or []]


def validate(doc, method=None):
    old = doc.get_doc_before_save()
    if (
        old
        and old.get("rehab_treatment_code")
        and doc.rehab_treatment_code != old.rehab_treatment_code
    ):
        A.fail("治疗项目编码创建后保持不变。")
    if not is_writing() and (
        (not old and doc.get("rehab_independent_catalog"))
        or (old and changed(doc, old, "rehab_independent_catalog"))
        or (old and changed(doc, old, "rehab_catalog_ready"))
        or (old and changed(doc, old, "rehab_properties_ready"))
        or (old and changed(doc, old, "rehab_resources_ready"))
    ):
        A.fail("治疗目录来源标记不能直接改写。", frappe.PermissionError)
    if doc.get("rehab_independent_catalog"):
        if doc.is_billable or doc.item or doc.rate:
            A.fail("此治疗目录的费用由医嘱项目关联的收费项目维护。")
    if not doc.get("rehab_treatment_code"):
        candidate = doc.item_code or "TX-" + uuid4().hex[:12].upper()
        doc.rehab_treatment_code = (
            candidate
            if not frappe.db.exists(
                TYPE, {"rehab_treatment_code": candidate, "name": ["!=", doc.name or ""]}
            )
            else "TX-" + uuid4().hex[:12].upper()
        )
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{1,39}", doc.rehab_treatment_code or ""):
        if not old or changed(doc, old, "rehab_treatment_code"):
            A.fail("治疗项目编码须为 2 至 40 位字母、数字、下划线或连字符。")
    doc.rehab_display_label = A.text(doc.get("rehab_display_label") or doc.therapy_type, 100)
    doc.rehab_category = A.text(doc.get("rehab_category"), 60, empty=True)
    P.validate(doc, old)
    D.validate(doc, old)
    try:
        R.requirements(doc)
    except ValueError as error:
        A.fail(str(error))
    if not old or changed(doc, old, "default_duration"):
        doc.default_duration = A.integer(doc.default_duration, 1, 1440)
    if not old or any(changed(doc, old, field) for field in ("default_duration", *DURATION_RANGE)):
        minimum, maximum = (doc.get(field) for field in DURATION_RANGE)
        if minimum or maximum:
            from rehab.prescription_rules import project_duration

            try:
                project_duration(doc.default_duration, minimum, maximum)
            except ValueError as error:
                A.fail(str(error))
    doc.rehab_gap_minutes = A.integer(doc.get("rehab_gap_minutes") or 0, 0, 10080)
    for field in ("rehab_requires_therapist", "rehab_requires_equipment"):
        doc.set(field, A.switch(cint(doc.get(field))))
    for field, (child, link, source) in TABLES.items():
        rows = doc.get(field) or []
        if len(rows) > 100:
            A.fail("每组关联资料最多允许 100 行。")
        keys = members(doc, field)
        unique = (
            [(row.company or "", row.department) for row in rows]
            if field == "rehab_departments"
            else [row.get(link) for row in rows]
        )
        if len(set(unique)) != len(unique):
            A.fail("关联资料存在重复行。")
        if field == "rehab_departments" and sum(cint(row.is_default) for row in rows) > 1:
            A.fail("执行科室只能设置一项默认值。")
        before = set(members(old, field)) if old else set()
        for row, key in zip(rows, keys):
            if not row.get(link):
                A.fail("请选择完整的关联资料。")
            if key in before:
                continue
            check_source(source, row.get(link), child, link)
            if field == "rehab_departments":
                row.is_default = A.switch(cint(row.is_default))
                if row.company:
                    check_source("Company", row.company, child, "company")
                    from rehab.department_mapping import assert_scope
                    assert_scope(row.company, row.department)
            elif frappe.db.get_value(source, row.get(link), "disabled"):
                A.fail("请选择启用的医嘱项目或设备类型。")
    preferred = doc.get("rehab_default_order_item")
    if preferred:
        if preferred not in {r.order_item for r in doc.get("rehab_order_items") or []}:
            A.fail("首选医嘱必须在本项目的关联医嘱中。")
        if not old or old.get("rehab_default_order_item") != preferred:
            if A.checked("Rehab Order Item", preferred).disabled:
                A.fail("首选医嘱已停用，请重新选择。")
    if old:
        # Configuration changes must not invalidate already scheduled work.
        if (any(changed(doc, old, key) for key in (*RULES, "rehab_catalog_disabled", *BOOKING_SETTINGS[:-1]))
            or fixed_rules(doc) != fixed_rules(old)) and frappe.db.exists(
            "Rehab Treatment Task",
            {"therapy_type": doc.name, "status": ["in", ["Scheduled", "Accepted"]]},
        ):
            A.fail("此治疗项目仍有待执行任务，请先处理任务后调整执行规则。")
        removed = {row.order_item for row in old.get("rehab_order_items") or []} - {
            row.order_item for row in doc.get("rehab_order_items") or []
        }
        if removed and frappe.db.exists(
            "Rehab Order",
            {
                "therapy_type": doc.name,
                "rehab_order_item": ["in", sorted(removed)],
                "status": ["not in", ["Cancelled", "Rejected"]],
            },
        ):
            A.fail("移除的关联仍被有效医嘱引用，请保留关联或先处理相关医嘱。")
    doc.rehab_catalog_ready = 1
    doc.rehab_resources_ready = 1


class TherapyCatalogMixin:
    def after_insert(self):
        # Healthcare otherwise creates an Item and Item Price unconditionally.
        if not self.get("rehab_independent_catalog"):
            return super().after_insert()


def project_settings(doc, prior=None):
    """Read-only compatibility projection; these keys are owned by Therapy Type."""
    result = dict(prior or {})
    result.update(
        display_label=doc.rehab_display_label or doc.therapy_type,
        category=doc.rehab_category or "",
        requires_therapist=bool(doc.rehab_requires_therapist),
        therapist_count=R.requirements(doc)["therapist_count"],
        reservation_required=bool(doc.rehab_booking_required),
        gap_minutes=cint(doc.rehab_gap_minutes),
        assessment=doc.rehab_project_kind == "Assessment",
        departments=[
            dict(name=row.department, default=bool(row.is_default), company=row.company or "")
            for row in doc.rehab_departments
        ],
        equipment_categories=[row.equipment_type for row in doc.rehab_equipment_types],
    )
    # Old clients use the legacy identifier to display order catalogue entries.
    previous_orders = {row["name"]: row for row in result.get("orders") or []}
    result["orders"] = []
    for row in doc.rehab_order_items:
        name = (
            frappe.db.get_value("Rehab Order Item", row.order_item, "source_legacy_id")
            or row.order_item
        )
        result["orders"].append(
            dict(
                previous_orders.get(name, {}),
                name=name,
                quantity=previous_orders.get(name, {}).get("quantity", 1),
            )
        )
    result["therapist_count"] = (
        max(1, cint(result.get("therapist_count"))) if doc.rehab_requires_therapist else 0
    )
    return result


def sync_projection(doc, method=None):
    if not doc.get("rehab_catalog_ready"):
        return
    from rehab.admin_project_api import settings_doc, save_config, SETTINGS
    from rehab.project_equipment import settings_name

    config = settings_doc(doc.name, lock=True)
    before = json.loads(config.data_json or "{}") if config else {}
    value = project_settings(doc, before)
    if value != before:
        save_config(doc.name, settings_name(doc.name), SETTINGS, value, config)


def archive_projection(doc, method=None):
    from rehab.admin_project_api import settings_doc, template_references, combinations_doc
    from rehab.admin_policy import controlled

    if doc.is_billable:
        A.fail("已有原生收费绑定的治疗项目请使用停用操作，保留历史追溯。")

    if template_references(doc.name):
        A.fail("此治疗项目仍被历史医嘱模板引用，请使用停用操作。")
    combinations = combinations_doc()
    if combinations and any(
        doc.name in row.get("projects", [])
        for row in json.loads(combinations.data_json or "{}").get("groups", [])
    ):
        A.fail("此治疗项目仍被执行组合引用，请先调整组合或使用停用。")
    config = settings_doc(doc.name, lock=True)
    if config:
        config.status = "Revoked"
        with controlled():
            config.save(ignore_permissions=True)


def apply_legacy_settings(doc, settings):
    """The old editor writes the same master, never a second writable mapping."""
    doc.rehab_display_label = settings.get("display_label") or doc.therapy_type
    doc.rehab_category = settings.get("category") or ""
    if "assessment" in settings:
        doc.rehab_project_kind = "Assessment" if settings["assessment"] else "Treatment"
    doc.rehab_requires_therapist = int(bool(settings.get("requires_therapist")))
    if "therapist_count" in settings:
        doc.rehab_therapist_count = settings["therapist_count"]
    if "reservation_required" in settings:
        doc.rehab_booking_required = int(bool(settings["reservation_required"]))
    doc.rehab_gap_minutes = settings.get("gap_minutes") or 0
    previous_quantities = {row.equipment_type: row.get("quantity") or 1 for row in doc.get("rehab_equipment_types") or []}
    doc.set("rehab_equipment_types", [dict(equipment_type=name, quantity=previous_quantities.get(name, 1)) for name in settings.get("equipment_categories") or []])
    doc.set(
        "rehab_departments",
        [
            dict(
                department=row["name"],
                company=row.get("company") or "",
                is_default=int(bool(row.get("default"))),
            )
            for row in settings.get("departments") or []
        ],
    )
    orders = []
    for row in settings.get("orders") or []:
        name = frappe.db.get_value(
            "Rehab Order Item", {"source_legacy_id": row["name"]}, "name"
        ) or frappe.db.exists("Rehab Order Item", row["name"])
        if not name:
            A.fail("关联医嘱项目尚未迁移，不能覆盖治疗项目配置。")
        orders.append(dict(order_item=name))
    doc.set("rehab_order_items", orders)


def order_items(therapy_type, lock=False):
    # Internal mapping lookup only. Callers still authorize every returned master.
    if lock:
        frappe.db.get_value(TYPE, therapy_type, "name", for_update=True)
    rows = frappe.qb.get_query(
        ORDER_TABLE,
        filters={"parent": therapy_type, "parenttype": TYPE, "parentfield": "rehab_order_items"},
        fields=["order_item"],
        order_by="idx",
        ignore_permissions=True,
        for_update=lock,
    ).run(as_dict=True)
    return [row.order_item for row in rows]


def assert_mapping(order_item, therapy_type):
    project_availability.require_active([therapy_type], lock=True)
    if order_item not in order_items(therapy_type, lock=True):
        A.fail("所选治疗项目未关联此医嘱项目，请核对治疗项目的可承接医嘱清单。")


def execution_department(therapy_type, company, encounter_department, lock=False):
    project = A.checked(TYPE, therapy_type, lock=lock)
    if not project.rehab_departments:
        return encounter_department
    configured = [row for row in project.rehab_departments if not row.company or row.company == company]
    department = next((row.department for row in configured if cint(row.is_default)), None)
    authorized = {row.department for row in configured}
    if not department and encounter_department in authorized:
        department = encounter_department
    if not department and len(authorized) == 1:
        department = next(iter(authorized))
    if not department:
        A.fail("请在治疗项目管理中为本机构设置适用的默认执行科室。")
    A.checked("Medical Department", department)
    return department


def assert_execution(order, device, start, end, exclude=None, lock=False):
    P.assert_care_setting(order.therapy_type, order.get("care_setting"), lock)
    project_availability.require_active([order.therapy_type], lock=lock)
    doc = frappe.get_doc(TYPE, order.therapy_type, for_update=lock)
    if doc.rehab_departments and not any(
        row.department == order.clinical_department
        and (not row.company or row.company == order.company)
        for row in doc.rehab_departments
    ):
        A.fail("治疗项目未配置为在本机构、医疗科室执行。")
    if doc.rehab_requires_equipment and not device:
        A.fail("此治疗项目要求设备，请选择符合条件且可用的设备。")
    gap = cint(doc.rehab_gap_minutes)
    if gap:
        # The treatment lock above serializes real bookings for this rule.
        filters = {
            "patient": order.patient,
            "therapy_type": order.therapy_type,
            "status": ["in", ["Scheduled", "Accepted", "Completed"]],
            "starts_at": ["<", end + timedelta(minutes=gap)],
            "ends_at": [">", start - timedelta(minutes=gap)],
        }
        if exclude:
            filters["name"] = ["not in", [exclude] if isinstance(exclude, str) else list(exclude)]
        if frappe.qb.get_query(
            "Rehab Treatment Task",
            filters=filters,
            fields=["name"],
            ignore_permissions=True,
            for_update=lock,
            limit=1,
        ).run(as_dict=True):
            A.fail("患者同一治疗项目的前后间隔不足，请调整排程时间。")


def child_rows(doc, field):
    child, link, source = TABLES[field]
    columns = ("company", "department", "is_default") if field == "rehab_departments" else ("equipment_type", "quantity") if field == "rehab_equipment_types" else (link,)
    readable = A.fields(child, columns, parent=TYPE)
    result, hidden = [], False
    for row in doc.get(field) or []:
        if not source_visible(source, row.get(link)) or (
            field == "rehab_departments"
            and row.company
            and not source_visible("Company", row.company)
        ):
            hidden = True
            continue
        value = {key: row.get(key) for key in readable}
        value["name"] = row.name
        if field == "rehab_order_items" and link in readable:
            detail = A.checked(source, row.get(link))
            for key in A.fields(source, ("item_name", "order_term", "default_sessions")):
                value[key] = detail.get(key)
        result.append(value)
    return result, hidden


def permissions(doc=None):
    from rehab.therapy_resources import native_right
    from rehab.therapy_reference_prices import can_read as can_read_prices
    read = A.fields(TYPE, FIELDS)
    write = A.fields(TYPE, FIELDS, "write")
    write = [field for field in write if field != "rehab_category"]
    # This native read-only flag is writable only through the checked API and
    # its scoped context, not through generic document writes.
    state_field = frappe.get_meta(TYPE).get_field("rehab_catalog_disabled")
    if (
        state_field
        and state_field.permlevel in frappe.get_meta(TYPE).get_permlevel_access("write")
        and state_field.fieldname in read
    ):
        write.append("rehab_catalog_disabled")
    if doc and doc.is_billable:
        # Editing native billable descriptions can update an ERP Item indirectly.
        write = [field for field in write if field != "description"]
    return dict(
        **P.rights(),
        can_read_reference_prices=can_read_prices(),
        can_read_tasks=native_right("read"),
        can_read_booking_rules=set(BOOKING_SETTINGS).issubset(A.fields(TYPE, BOOKING_SETTINGS)),
        read_fields=read,
        write_fields=write,
        can_read_state=set(("disabled", "rehab_catalog_disabled")).issubset(
            A.fields(TYPE, ("disabled", "rehab_catalog_disabled"))
        ),
        can_create=A.can(TYPE, "create"),
        can_select_orders=A.can("Rehab Order Item", "read"),
        child_read_fields={
            field: A.fields(
                child,
                ("company", "department", "is_default")
                if field == "rehab_departments"
                else ("equipment_type", "quantity") if field == "rehab_equipment_types" else (link,),
                parent=TYPE,
            )
            for field, (child, link, _) in TABLES.items()
        },
        child_write_fields={
            field: A.fields(
                child,
                ("company", "department", "is_default")
                if field == "rehab_departments"
                else ("equipment_type", "quantity") if field == "rehab_equipment_types" else (link,),
                "write",
                parent=TYPE,
            )
            for field, (child, link, _) in TABLES.items()
        },
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_options():
    A.require(TYPE, "read")
    from rehab.therapy_center import options
    return A.no_store(dict(**permissions(), **options()))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_treatments(
    current=1,
    page_size=20,
    keyword="",
    category="",
    department="",
    disabled=None,
    project_kind="",
    care_setting="",
    order_item="",
):
    A.require(TYPE, "read")
    rights = permissions()
    readable = A.fields(TYPE, SCALARS)
    criteria = directory_filters(rights, readable, keyword, category, department, disabled, project_kind, care_setting, order_item)
    return _treatments(current,page_size,readable,rights,criteria)


def directory_filters(rights, readable, keyword="", category="", department="", disabled=None, project_kind="", care_setting="", order_item=""):
    criteria = {"filters": {}}
    if category:
        if "rehab_category_ref" not in readable:
            A.fail("缺少分类字段读取权限。", frappe.PermissionError)
        P.select_source(P.CATEGORY, category, "rehab_category_ref")
        criteria["filters"]["rehab_category_ref"] = A.text(category)
    for field, value, options in (
        ("rehab_project_kind", project_kind, ("Treatment", "Assessment")),
    ):
        if value:
            if value not in options or field not in readable:
                A.fail("项目性质筛选无效或无权读取。", frappe.PermissionError)
            criteria["filters"][field] = value
    if care_setting:
        if care_setting not in P.CARE or P.CARE[care_setting] not in readable:
            A.fail("适用场景筛选无效或无权读取。", frappe.PermissionError)
        criteria["filters"][P.CARE[care_setting]] = 1
    if disabled not in (None, ""):
        if not rights["can_read_state"]:
            A.fail("缺少项目状态字段读取权限。", frappe.PermissionError)
        state = A.integer(disabled, 0, 1)
        if state:
            criteria["or_filters"] = {"disabled": 1, "rehab_catalog_disabled": 1}
        else:
            criteria["filters"].update(project_availability.active_filters())
    if keyword:
        pattern = A.like(keyword)
        # Keep keyword and status OR groups independent.
        names = A.query(
            TYPE,
            fields=["name"],
            or_filters={
                key: ["like", pattern]
                for key in (
                    "rehab_treatment_code",
                    "rehab_display_label",
                    "rehab_short_name",
                    "rehab_search_code",
                )
                if key in readable
            },
            limit=None,
        )
        criteria["filters"]["name"] = ["in", [row.name for row in names]]
    if department:
        check_source("Medical Department", department, DEPT_TABLE, "department")
        names = frappe.get_all(
            DEPT_TABLE,
            filters={
                "department": department,
                "parenttype": TYPE,
                "parentfield": "rehab_departments",
            },
            pluck="parent",
        )
        existing = criteria["filters"].get("name")
        criteria["filters"]["name"] = [
            "in",
            sorted(set(names) & set(existing[1]) if existing else set(names)),
        ]
    if order_item:
        A.checked("Rehab Order Item", order_item)
        if (
            "rehab_order_items" not in rights["read_fields"]
            or "order_item" not in rights["child_read_fields"]["rehab_order_items"]
        ):
            A.fail("缺少医嘱关联字段读取权限。", frappe.PermissionError)
        names = frappe.get_all(
            ORDER_TABLE,
            filters={
                "parenttype": TYPE,
                "parentfield": "rehab_order_items",
                "order_item": order_item,
            },
            pluck="parent",
        )
        existing = criteria["filters"].get("name")
        criteria["filters"]["name"] = [
            "in",
            sorted(set(names) & set(existing[1]) if existing else set(names)),
        ]
    return criteria


def _treatments(current,page_size,readable,rights,criteria):
    size = A.integer(page_size)
    rows = A.query(
        TYPE,
        fields=["name", "modified", *readable],
        offset=(A.integer(current, 1, 1000000) - 1) * size,
        limit=size,
        order_by="modified desc,name",
        **criteria,
    )
    for row in rows:
        doc = frappe.get_doc(TYPE, row.name)
        P.present(doc, row)
        if rights["can_read_state"]:
            row["enabled"] = project_availability.enabled(doc)
        row["can_edit"] = A.can(TYPE, "write", doc)
        for field in TABLES:
            if field in rights["read_fields"]:
                visible, restricted = child_rows(doc, field)
                row[field] = visible
                if restricted:
                    row["hidden_links"] = True
        redact_default(row)
    count = A.query(
        TYPE, fields=[{"COUNT": "name", "as": "total"}], limit=1, order_by=None, **criteria
    )
    return A.no_store(dict(data=rows, total=int(count[0].total), success=True, **rights))


def redact_default(row):
    if row.get("rehab_default_order_item") not in {r.get("order_item") for r in row.get("rehab_order_items", [])}:
        row.pop("rehab_default_order_item", None)


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_treatment(name):
    doc = A.checked(TYPE, name)
    rights = permissions(doc)
    item = {
        field: doc.get(field)
        for field in ("name", "modified", *rights["read_fields"])
        if field not in TABLES
    }
    hidden = False
    P.present(doc, item)
    for field in TABLES:
        if field in rights["read_fields"]:
            item[field], blocked = child_rows(doc, field)
            hidden |= blocked
    redact_default(item)
    return A.no_store(
        dict(
            item=item,
            enabled=project_availability.enabled(doc) if rights["can_read_state"] else None,
            native_disabled=bool(doc.disabled)
            if "disabled" in A.fields(TYPE, ["disabled"])
            else None,
            can_edit=A.can(TYPE, "write", doc),
            can_delete=A.can(TYPE, "delete", doc),
            hidden_links=hidden,
            definition=D.output(item, rights["read_fields"]),
            **rights,
        )
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_options(field, keyword="", company=""):
    A.require(TYPE, "read")
    choices = {
        "rehab_category_ref": (P.CATEGORY, TYPE),
        "rehab_assessment_template": (P.TEMPLATE, TYPE),
        "order_item": ("Rehab Order Item", ORDER_TABLE),
        "department": ("Medical Department", DEPT_TABLE),
        "company": ("Company", DEPT_TABLE),
        "equipment_type": ("Rehab Equipment Type", EQUIPMENT_TABLE),
    }
    if field not in choices:
        A.fail("关联字段无效。")
    source, reference = choices[field]
    if not (A.can(source, "read") or A.can(source, "select")):
        A.fail("缺少关联资料的读取或选择权限。", frappe.PermissionError)
    if field == "department":
        from rehab.department_mapping import choices
        return A.no_store(choices(company, keyword))
    options = A.link_options(source, keyword, reference, field)
    if field in ("order_item", "equipment_type", "rehab_category_ref"):
        options = [
            row for row in options if not frappe.db.get_value(source, row["value"], "disabled")
        ]
    if field == "rehab_category_ref" and A.can(P.CATEGORY, "read"):
        if "category_name" in A.fields(P.CATEGORY, ["category_name"]):
            for row in options:
                row["label"] = A.checked(P.CATEGORY, row["value"]).category_name
    if field == "order_item" and A.can(source, "read"):
        readable = A.fields(source, ("item_name", "order_term", "default_sessions"))
        for row in options:
            if source_visible(source, row["value"]):
                doc = frappe.get_doc(source, row["value"])
                row.update({key: doc.get(key) for key in readable})
                row["label"] = (
                    f"{row['value']} · {doc.item_name}" if "item_name" in readable else row["value"]
                )
    return A.no_store(options)


def set_rows(doc, field, rows):
    child, link, _ = TABLES[field]
    columns = ("company", "department", "is_default") if field == "rehab_departments" else ("equipment_type", "quantity") if field == "rehab_equipment_types" else (link,)
    allowed = A.fields(child, columns, "write", parent=TYPE)
    if not isinstance(rows, list) or len(rows) > 100:
        A.fail("关联资料格式无效。")
    old = {row.name: row for row in doc.get(field) or []}
    result = []
    for value in rows:
        value = A.payload(value, ("name", *allowed))
        if value.get("name"):
            if value["name"] not in old:
                A.fail("关联行不属于当前治疗项目。", frappe.PermissionError)
            row = old[value["name"]]
            row.update({key: value[key] for key in allowed if key in value})
            result.append(row)
        else:
            result.append({key: value[key] for key in allowed if key in value})
    # Never let a scoped client silently remove rows it could not read.
    submitted = {value.get("name") for value in rows}
    for row in old.values():
        if row.name not in submitted:
            visible, _ = child_rows(doc, field)
            if row.name not in {entry["name"] for entry in visible}:
                A.fail("此关联包含账号无权查看的资料，不能覆盖。", frappe.PermissionError)
            if set(allowed) != set(columns):
                A.fail("关联字段权限不足，不能移除关联行。", frappe.PermissionError)
    doc.set(field, result)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_treatment(data):
    return persist(prepare_treatment(data))


def next_code():
    from frappe.model.naming import make_autoname

    while True:
        code = make_autoname("ZL-.######")
        if not re.fullmatch(r"ZL-[0-9]{6}", code):
            A.fail("治疗项目六位编号已用尽，请核对编码流水。")
        if not frappe.db.get_value(TYPE, {"rehab_treatment_code": code}, "name", for_update=True):
            return code


def prepare_treatment(data, *, preview=False):
    data = A.payload(data, ("name", "modified", "values"))
    if data.get("name"):
        doc = A.checked(TYPE, data["name"], "write", lock=not preview)
        A.version(doc, data.get("modified"))
    else:
        A.require(TYPE, "create")
        doc = frappe.new_doc(TYPE)
        # Technical compatibility fields only; no Item or Item Price is created.
        group = frappe.db.exists(
            "Item Group", {"name": "Services", "is_group": 0}
        ) or frappe.db.get_value("Item Group", {"is_group": 0}, "name")
        if not group:
            A.fail("系统尚未初始化项目组，请联系系统管理员。")
        doc.update(
            dict(
                rehab_independent_catalog=1,
                item_code="REHAB-TX-" + uuid4().hex,
                item_group=group,
                is_billable=0,
                rate=0,
            )
        )
    values = A.payload(data.get("values"), permissions(doc)["write_fields"]).copy()
    for field in (
        "rehab_catalog_disabled",
        "rehab_requires_therapist",
        "rehab_requires_equipment",
        "rehab_booking_required",
        *P.CARE.values(),
    ):
        if field in values:
            values[field] = A.switch(values[field])
    if (
        not doc.is_new()
        and "rehab_catalog_disabled" in values
        and not values["rehab_catalog_disabled"]
        and doc.disabled
    ):
        A.fail("原生治疗项目已停用，请先通过原有流程核对；康复目录不能覆盖原生状态。")
    if "description" in values:
        values["description"] = A.text(values["description"], 2000, empty=True)
    for field in TABLES:
        if field in values:
            set_rows(doc, field, values.pop(field))
    doc.update(values)
    if doc.is_new():
        doc.therapy_type = A.text(doc.rehab_display_label, 100)
        doc.item_name = doc.therapy_type
        if not doc.rehab_treatment_code:
            doc.rehab_treatment_code = "ZL-PREVIEW" if preview else next_code()
    return doc


def persist(doc, detail=''):
    with writing():
        doc.save()
    A.audit(doc, "维护治疗项目", detail)
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def delete_treatment(data):
    data = A.payload(data, ("name", "modified"))
    doc = A.checked(TYPE, data.get("name"), "delete", lock=True)
    A.version(doc, data.get("modified"))
    if doc.is_billable or A.linked(doc):
        A.fail("此治疗项目已有收费绑定或业务引用，请使用停用操作保留历史。")
    frappe.delete_doc(TYPE, doc.name)
    return A.no_store(dict(deleted=True))
