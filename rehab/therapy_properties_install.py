"""Idempotent metadata-only migration for treatment properties."""

import json

import frappe

from rehab.therapy_properties import TYPE, CATEGORY, TEMPLATE, CARE, search_code


def extensions():
    return [
        dict(fieldname="rehab_short_name", label="项目简称", fieldtype="Data"),
        dict(fieldname="rehab_search_code", label="拼音码", fieldtype="Data"),
        dict(
            fieldname="rehab_category_ref", label="治疗分类字典", fieldtype="Link", options=CATEGORY
        ),
        dict(
            fieldname="rehab_project_kind",
            label="项目性质",
            fieldtype="Select",
            options="Treatment\nAssessment",
            default="Treatment",
        ),
        dict(
            fieldname="rehab_assessment_template",
            label="评估模板",
            fieldtype="Link",
            options=TEMPLATE,
            depends_on="eval:doc.rehab_project_kind=='Assessment'",
        ),
        *[
            dict(fieldname=field, label=label, fieldtype="Check", default="1")
            for field, label in zip(CARE.values(), ("适用门诊", "适用住院治疗区", "适用床旁"))
        ],
        dict(
            fieldname="rehab_properties_ready",
            label="基础属性已迁移",
            fieldtype="Check",
            default="0",
            hidden=1,
            read_only=1,
            no_copy=1,
        ),
    ]


def install():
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
                frappe.throw("治疗项目基础属性存在字段配置冲突。")
        else:
            missing.append(field)
    if missing:
        create_custom_fields({TYPE: missing}, update=False)
    for name in frappe.get_all(
        TYPE, filters={"rehab_properties_ready": 0}, pluck="name", order_by="name"
    ):
        doc = frappe.get_doc(TYPE, name, for_update=True)
        config = settings_doc(name)
        settings = json.loads(config.data_json or "{}") if config else {}
        label = (doc.rehab_category or "").strip()
        category = (
            frappe.db.get_value(CATEGORY, {"category_name": label}, "name") if label else None
        )
        if label and not category:
            category = (
                frappe.get_doc(
                    dict(doctype=CATEGORY, category_name=label, sort_order=0, disabled=0)
                )
                .insert(ignore_permissions=True)
                .name
            )
        frappe.db.set_value(
            TYPE,
            name,
            dict(
                rehab_short_name="",
                rehab_search_code=search_code(doc.rehab_display_label or doc.therapy_type),
                rehab_category_ref=category,
                rehab_project_kind="Assessment" if settings.get("assessment") else "Treatment",
                **dict.fromkeys(CARE.values(), 1),
                rehab_properties_ready=1,
            ),
            update_modified=False,
        )
    # Existing clinical documents, prices, native identities, role grants and
    # treatment timestamps are deliberately untouched. Missing legacy assessment
    # templates stay unset and are shown as requiring configuration.
