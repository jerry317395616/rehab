"""Additive phase-three metadata. Existing roles and treatment data are preserved."""

import frappe

SETTINGS = (
    "rehab_fixed_slots_only",
    "rehab_group_enabled",
    "rehab_group_capacity",
    "rehab_group_equipment_mode",
    "rehab_fixed_slots",
)


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    definitions = {
        "Therapy Type": [
            dict(
                fieldname="rehab_fixed_slots_only",
                label="仅按固定时段预约",
                fieldtype="Check",
                default="0",
            ),
            dict(
                fieldname="rehab_group_enabled",
                label="允许团体治疗",
                fieldtype="Check",
                default="0",
            ),
            dict(
                fieldname="rehab_group_capacity", label="团体人数上限", fieldtype="Int", default="1"
            ),
            dict(
                fieldname="rehab_group_equipment_mode",
                label="团体设备使用方式",
                fieldtype="Select",
                options="Shared\nPerPatient",
                default="PerPatient",
            ),
            dict(
                fieldname="rehab_fixed_slots",
                label="固定预约时段",
                fieldtype="Table",
                options="Rehab Fixed Slot",
            ),
        ],
        "Rehab Treatment Task": [
            dict(
                fieldname="rehab_group_session",
                label="团体场次",
                fieldtype="Link",
                options="Rehab Group Session",
                read_only=1,
                no_copy=1,
                search_index=1,
            ),
            dict(
                fieldname="rehab_booking_series",
                label="批量预约",
                fieldtype="Link",
                options="Rehab Booking Series",
                read_only=1,
                no_copy=1,
                search_index=1,
            ),
        ],
    }
    for doctype, fields in definitions.items():
        missing = []
        for field in fields:
            old = frappe.get_meta(doctype).get_field(field["fieldname"])
            if old and (
                old.fieldtype != field["fieldtype"] or (old.options or None) != field.get("options")
            ):
                frappe.throw("预约规则字段存在配置冲突，请核对后更新。")
            if not old:
                missing.append(field)
        if missing:
            create_custom_fields({doctype: missing}, update=False)
