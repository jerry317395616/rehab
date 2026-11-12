"""Resource fields belong to Rehab; existing tasks remain legacy single-resource tasks."""

import json

import frappe


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    definitions = [
        ("rehab_therapist_count", "全程参与治疗师人数", "Int", "1"),
        ("rehab_booking_required", "须提前预约", "Check", "1"),
        ("rehab_equipment_count", "未限定类型时设备数量", "Int", "1"),
        ("rehab_equipment_mode", "设备组合方式", "Select", "Any"),
        ("rehab_room_buffer", "场地结束后准备分钟", "Int", "0"),
        ("rehab_equipment_buffer", "设备结束后准备分钟", "Int", "0"),
    ]
    fields = []
    for name, label, kind, default in definitions:
        field = dict(fieldname=name, label=label, fieldtype=kind, default=default)
        if kind == "Select":
            field["options"] = "Any\nAll"
        current = frappe.get_meta("Therapy Type").get_field(name)
        if current and (
            current.fieldtype != kind or (current.options or None) != field.get("options")
        ):
            frappe.throw("治疗项目人员资源字段配置冲突，请核对后更新。")
        if not current:
            fields.append(field)
    if fields:
        create_custom_fields({"Therapy Type": fields}, update=False)
    if not frappe.get_meta("Therapy Type").get_field("rehab_resources_ready"):
        create_custom_fields(
            {
                "Therapy Type": [
                    dict(
                        fieldname="rehab_resources_ready",
                        label="人员资源属性已迁移",
                        fieldtype="Check",
                        default="0",
                        read_only=1,
                        hidden=1,
                        no_copy=1,
                    )
                ]
            },
            update=False,
        )
    from rehab.admin_project_api import settings_doc

    for name in frappe.get_all("Therapy Type", filters={"rehab_resources_ready": 0}, pluck="name"):
        config = settings_doc(name, lock=True)
        settings = json.loads(config.data_json or "{}") if config else {}
        count = settings.get("therapist_count", 1)
        if not isinstance(count, int) or not 0 <= count <= 50:
            # Historical unsupported values remain in their original source.
            count = 1
        values = dict(rehab_therapist_count=count or 1, rehab_resources_ready=1)
        if type(settings.get("reservation_required")) is bool:
            values["rehab_booking_required"] = int(settings["reservation_required"])
        frappe.db.set_value("Therapy Type", name, values, update_modified=False)
