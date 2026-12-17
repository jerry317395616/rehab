"""Treatment-owned fixed slots and group configuration, protected by native field rights."""
from rehab.function_access import business_whitelist, business_functions

import frappe

from rehab import booking_rules as R, charge_access as A
from rehab.booking_install import SETTINGS


def checked(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (ValueError, TypeError) as error:
        A.fail(str(error))


def validate(doc, method=None):
    if not doc.meta.get_field("rehab_fixed_slots"):
        return
    slots = doc.get("rehab_fixed_slots") or []
    if len(slots) > 100:
        A.fail("每个治疗项目最多维护 100 个固定时段。")
    if doc.get("rehab_fixed_slots_only") and not any(row.enabled for row in slots):
        A.fail("仅按固定时段预约时，须配置至少一个启用时段。")
    checked(R.integer, doc.get("rehab_group_capacity") or 1, 1, 50, "团体人数上限")
    if doc.get("rehab_group_equipment_mode") not in (None, "", "Shared", "PerPatient"):
        A.fail("团体设备使用方式无效。")
    old = doc.get_doc_before_save()
    prior = {r.name: r for r in old.get("rehab_fixed_slots") or []} if old else {}
    seen = set()
    for row in slots:
        value = checked(R.slot, row)
        key = tuple(
            str(value[k])
            for k in (
                "company",
                "department",
                "weekday",
                "starts_at",
                "ends_at",
                "valid_from",
                "valid_to",
            )
        )
        if key in seen:
            A.fail("固定预约时段不能重复。")
        seen.add(key)
        before = prior.get(row.name)
        if before and all(str(row.get(k) or "") == str(before.get(k) or "") for k in value):
            continue
        for dt, name in (
            ("Company", row.company),
            ("Medical Department", row.department),
            ("User", row.assigned_to),
            ("Rehab Resource", row.room),
        ):
            if name:
                A.checked(dt, name)
        if row.room:
            room = frappe.get_doc("Rehab Resource", row.room)
            if (
                room.resource_type != "Room"
                or not room.enabled
                or (room.company, room.department) != (row.company, row.department)
            ):
                A.fail("默认场地须启用，并属于时段的机构和科室。")
        if row.assigned_to:
            account = frappe.get_doc("User", row.assigned_to)
            if (
                not account.enabled
                or account.user_type != "System User"
                or "Rehab Therapist" not in business_functions(row.assigned_to)
            ):
                A.fail("默认主治疗师须为已启用、具有康复治疗师角色的系统账号。")


def field_access(right):
    if set(A.fields("Therapy Type", SETTINGS, right)) != set(SETTINGS):
        A.fail("当前账号缺少预约规则字段权限。", frappe.PermissionError)
    child = frappe.get_meta("Rehab Fixed Slot")
    names = [f.fieldname for f in child.fields]
    if set(A.fields(child.name, names, right, parent="Therapy Type")) != set(names):
        A.fail("当前账号缺少固定时段字段权限。", frappe.PermissionError)


@business_whitelist()
def get_settings(therapy_type):
    doc = A.checked("Therapy Type", therapy_type)
    field_access("read")
    value = {key: doc.get(key) for key in SETTINGS if key != "rehab_fixed_slots"}
    value["rehab_group_capacity"] = value["rehab_group_capacity"] or 1
    value["rehab_group_equipment_mode"] = value["rehab_group_equipment_mode"] or "PerPatient"
    value["rehab_fixed_slots"] = [
        {
            key: row.get(key)
            for key in (
                "name",
                "enabled",
                "company",
                "department",
                "weekday",
                "starts_at",
                "ends_at",
                "valid_from",
                "valid_to",
                "assigned_to",
                "room",
            )
        }
        for row in doc.get("rehab_fixed_slots") or []
    ]
    value.update(
        modified=str(doc.modified),
        can_edit=A.can("Therapy Type", "write", doc)
        and set(A.fields("Therapy Type", SETTINGS, "write")) == set(SETTINGS),
    )
    return A.no_store(value)


@business_whitelist()
def search_options(field, keyword=""):
    A.require("Therapy Type", "read")
    field_access("read")
    doctype = {
        "company": "Company",
        "department": "Medical Department",
        "assigned_to": "User",
        "room": "Rehab Resource",
    }.get(field)
    if not doctype:
        A.fail("不支持此关联字段。")
    A.require(doctype, "read")
    filters = (
        {"enabled": 1, "resource_type": "Room"}
        if field == "room"
        else {"enabled": 1, "user_type": "System User"}
        if field == "assigned_to"
        else {}
    )
    title = frappe.get_meta(doctype).title_field
    visible_title = title and title in A.fields(doctype, [title])
    search = {"name": ["like", A.like(keyword)]}
    if visible_title:
        search[title] = ["like", A.like(keyword)]
    rows = A.query(
        doctype,
        fields=["name", title] if visible_title and title != "name" else ["name"],
        filters=filters,
        or_filters=search,
        limit=30,
    )
    return A.no_store(
        [
            dict(value=r.name, label=(r.get(title) or r.name) if visible_title else r.name)
            for r in rows
            if field != "assigned_to" or "Rehab Therapist" in business_functions(r.name)
        ]
    )


@business_whitelist(methods=["POST"])
def save_settings(therapy_type, expected_modified, data):
    from rehab.screening_api import atomic

    return atomic(_save_settings)(therapy_type, expected_modified, data)


def _save_settings(therapy_type, expected_modified, data):
    doc = A.checked("Therapy Type", therapy_type, "write", lock=True)
    A.version(doc, expected_modified)
    apply_settings(doc, data)
    doc.save()
    return get_settings(therapy_type)


def apply_settings(doc, data):
    field_access("read")
    field_access("write")
    value = A.payload(data, SETTINGS).copy()
    if set(value) != set(SETTINGS):
        A.fail("请提交完整预约规则。")
    raw = value.pop("rehab_fixed_slots")
    if not isinstance(raw, list) or len(raw) > 100:
        A.fail("固定时段格式或数量无效。")
    rows = []
    allowed = {r.name for r in doc.get("rehab_fixed_slots") or []}
    for row in raw:
        row = A.payload(
            row,
            (
                "name",
                "enabled",
                "company",
                "department",
                "weekday",
                "starts_at",
                "ends_at",
                "valid_from",
                "valid_to",
                "assigned_to",
                "room",
            ),
        )
        if row.get("name") and row["name"] not in allowed:
            A.fail("固定时段标识已经变化，请重新加载。")
        rows.append(row.copy())
    for field in ("rehab_fixed_slots_only", "rehab_group_enabled"):
        value[field] = A.switch(value[field])
    value["rehab_group_capacity"] = checked(
        R.integer, value["rehab_group_capacity"], 1, 50, "团体人数上限"
    )
    doc.update(value)
    doc.set("rehab_fixed_slots", rows)


def fixed_starts(order, dates, duration):
    """None keeps ordinary scheduling. An empty list means no matching fixed slots."""
    doc = frappe.get_doc("Therapy Type", order.therapy_type)
    if not doc.get("rehab_fixed_slots_only"):
        return None
    return checked(R.fixed_starts, doc.get("rehab_fixed_slots") or [], order.company,
                   order.clinical_department, dates, duration)


def assert_slot(order, start, end):
    doc = frappe.get_doc("Therapy Type", order.therapy_type)
    if doc.get("rehab_fixed_slots_only") and not any(
        checked(R.matches, row, order.company, order.clinical_department, start, end)
        for row in doc.get("rehab_fixed_slots") or []
    ):
        A.fail("该治疗项目仅允许按当前有效的固定时段预约。")
