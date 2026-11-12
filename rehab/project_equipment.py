"""Equipment category constraints shared by booking and optimization."""

import json

import frappe

from rehab.admin_policy import RECORD, digest

TYPE = "Rehab Equipment Type"


def settings_name(therapy_type):
    return "THERAPY-CONFIG-" + digest(therapy_type)


def category_options():
    return frappe.get_all(TYPE, pluck="name", order_by="name asc")


def category_reference(value):
    if not isinstance(value, str) or not value or len(value) > 140:
        frappe.throw("设备类型编号无效。")
    name = frappe.db.exists(TYPE, value)
    if not name:
        frappe.throw("所选设备类型不存在，请刷新后重选。")
    return name


def allowed_categories(therapy_type, lock=False):
    if frappe.get_meta("Therapy Type").has_field("rehab_equipment_types"):
        if lock:
            frappe.db.sql("SELECT name FROM `tabTherapy Type` WHERE name=%s LOCK IN SHARE MODE", therapy_type)
        rows = frappe.qb.get_query("Rehab Therapy Equipment Type", filters={"parent": therapy_type,
            "parenttype": "Therapy Type", "parentfield": "rehab_equipment_types"}, fields=["equipment_type"],
            ignore_permissions=True, for_update=lock).run(as_dict=True)
        return {row.equipment_type for row in rows}
    if lock:
        # The catalogue locks this same row before updating its settings. Use
        # a current read even when the project did not previously have settings.
        frappe.db.sql("SELECT name FROM `tabTherapy Type` WHERE name=%s LOCK IN SHARE MODE", therapy_type)
    rows = frappe.db.sql(
        f"SELECT data_json FROM `tab{RECORD}` WHERE name=%s AND status='Active'"
        + (" LOCK IN SHARE MODE" if lock else ""),
        settings_name(therapy_type), pluck=True,
    )
    return set(json.loads(rows[0] or "{}").get("equipment_categories") or ()) if rows else set()


def resource_categories(resources, lock=False):
    equipment = [row for row in resources if row.resource_type == "Equipment"]
    assets = sorted({row.asset for row in equipment if row.get("asset") and not row.get("equipment_category")})
    by_asset = {}
    if assets:
        rows = frappe.db.sql(
            "SELECT name, asset_category FROM tabAsset WHERE name IN %s ORDER BY name"
            + (" LOCK IN SHARE MODE" if lock else ""),
            (tuple(assets),),
        )
        by_asset = dict(rows)
    return {row.name: row.get("equipment_category") or by_asset.get(row.get("asset")) for row in equipment}


def assert_match(therapy_type, device, lock=False):
    if not device:
        return
    allowed = allowed_categories(therapy_type, lock)
    if allowed and resource_categories([device], lock)[device.name] not in allowed:
        frappe.throw("所选设备类型与治疗项目不匹配，请选择项目允许的设备。")


def protect_category(doc):
    if frappe.db.table_exists(RECORD) and frappe.db.sql(
        f"""SELECT name FROM `tab{RECORD}` WHERE kind='therapy_item_settings' AND status='Active'
            AND JSON_CONTAINS(data_json, JSON_QUOTE(%s), '$.equipment_categories') LIMIT 1""",
        doc.name,
    ):
        frappe.throw("该设备类型已被治疗项目引用，请先调整项目的适用设备类型。")
