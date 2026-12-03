"""Declarative treatment master data; saving these flags creates no workflow."""

import json

import frappe

from rehab import charge_access as A
from rehab.role_catalog import TREATMENT_EXECUTION_ROLES
from rehab.treatment_execution_role import FIELD as EXECUTION_ROLE

TYPE = "Therapy Type"
CHOICES = {
    "rehab_execution_mode": ("Serial", "Parallel"),
    "rehab_booking_mode": ("Personnel", "Equipment"),
    EXECUTION_ROLE: TREATMENT_EXECUTION_ROLES,
}
FLAGS = {
    "rehab_is_package": "组套",
    "rehab_auto_split": "自拆",
    "rehab_multi_booking": "多人预约",
    "rehab_batch_booking": "批量预约",
    "rehab_online_booking": "线上预约",
    "rehab_fixed_time_booking": "固定时段",
    "rehab_independent_booking": "独立预约",
    "rehab_reverse_association": "反向关联",
    "rehab_therapist_prescribing": "治疗师开单",
    "rehab_charge_on_execution": "执行计费",
    "rehab_bedside_treatment": "床旁治疗",
}
FIELDS = (*CHOICES, "rehab_booking_limit", *FLAGS)


def validate(doc, old):
    if old and doc.get("rehab_definition_ready") != old.get("rehab_definition_ready"):
        A.fail("治疗项目属性迁移标记不能直接改写。", frappe.PermissionError)
    for field, choices in CHOICES.items():
        value = doc.get(field) or choices[0]
        if value not in choices:
            A.fail("执行模式、预约模式或执行岗位无效。")
        doc.set(field, value)
    doc.rehab_booking_limit = A.integer(
        1 if doc.get("rehab_booking_limit") in (None, "") else doc.rehab_booking_limit, 1, 500
    )
    for field in FLAGS:
        doc.set(field, A.switch(0 if doc.get(field) is None else doc.get(field)))
    doc.rehab_definition_ready = 1


def extensions():
    return [
        *[
            dict(
                fieldname=field,
                label=label,
                fieldtype="Select",
                options="\n".join(choices),
                default=choices[0],
            )
            for (field, choices), label in zip(CHOICES.items(), ("执行模式", "预约模式", "执行岗位"))
        ],
        dict(fieldname="rehab_booking_limit", label="预约数量限制", fieldtype="Int", default="1"),
        *[
            dict(fieldname=field, label=label, fieldtype="Check", default="0")
            for field, label in FLAGS.items()
        ],
        dict(
            fieldname="rehab_definition_ready",
            label="项目定义属性已迁移",
            fieldtype="Check",
            default="0",
            hidden=1,
            read_only=1,
            no_copy=1,
        ),
    ]


def install():
    """Add fields once; never rewrite existing scheduling settings or prices."""
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    from rehab.admin_project_api import settings_doc

    meta = frappe.get_meta(TYPE)
    missing = []
    for field in extensions():
        prior = meta.get_field(field["fieldname"])
        if prior:
            if (
                prior.fieldtype != field["fieldtype"]
                or bool(prior.read_only) != bool(field.get("read_only"))
                or (prior.options or None) != field.get("options")
            ):
                frappe.throw("治疗项目定义属性存在字段配置冲突。")
        else:
            missing.append(field)
    if missing:
        create_custom_fields({TYPE: missing}, update=False)
    for name in frappe.get_all(
        TYPE, filters={"rehab_definition_ready": 0}, pluck="name", order_by="name"
    ):
        doc = frappe.get_doc(TYPE, name, for_update=True)
        config = settings_doc(name)
        legacy = json.loads(config.data_json or "{}") if config else {}
        # The old fixed-slot table and group capacity keep their original runtime
        # meaning. New declarative flags have no scheduling side effects.
        limit = legacy.get("reservation_limit") or doc.get("rehab_group_capacity") or 1
        frappe.db.set_value(
            TYPE,
            name,
            {
                **dict.fromkeys(FLAGS, 0),
                "rehab_execution_mode": "Serial",
                "rehab_booking_mode": "Personnel",
                "rehab_booking_limit": max(1, min(500, int(limit))),
                "rehab_multi_booking": int(
                    bool(legacy.get("shared_reservation") or doc.get("rehab_group_enabled"))
                ),
                "rehab_fixed_time_booking": int(bool(doc.get("rehab_fixed_slots_only"))),
                "rehab_definition_ready": 1,
            },
            update_modified=False,
        )


def output(values, readable):
    """Stable, permission-filtered data for consumers of the master definition."""
    return {
        "schema_version": 1,
        "attributes": {field: values.get(field) for field in readable if field in values},
    }
