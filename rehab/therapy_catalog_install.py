"""Additive treatment catalogue migration, without clinical or permission rewrites."""

import json
import re
from uuid import uuid4

import frappe

from rehab.therapy_catalog import DURATION_RANGE, TYPE, TABLES, apply_legacy_settings, project_settings


DEFAULT_ORDER = dict(fieldname="rehab_default_order_item", label="首选医嘱项目",
                     fieldtype="Link", options="Rehab Order Item", no_copy=1)


def install_default():
    sync_fields([DEFAULT_ORDER])


def extensions():
    fields = [
        DEFAULT_ORDER.copy(),
        dict(
            fieldname="rehab_treatment_code",
            label="治疗项目编码",
            fieldtype="Data",
            unique=1,
            no_copy=1,
        ),
        dict(fieldname="rehab_display_label", label="治疗项目名称", fieldtype="Data"),
        dict(fieldname="rehab_category", label="治疗分类", fieldtype="Data"),
        dict(
            fieldname="rehab_requires_therapist", label="需要治疗师", fieldtype="Check", default="1"
        ),
        dict(
            fieldname="rehab_requires_equipment", label="需要设备", fieldtype="Check", default="0"
        ),
        dict(
            fieldname="rehab_gap_minutes",
            label="同一患者项目前后间隔（分钟）",
            fieldtype="Int",
            default="0",
        ),
        *[
            dict(fieldname=field, label=label, fieldtype="Int", default="0")
            for field, label in zip(DURATION_RANGE, ("单次最短时长（分钟）", "单次最长时长（分钟）"))
        ],
        *[
            dict(fieldname=field, label=label, fieldtype="Table", options=TABLES[field][0])
            for field, label in (
                ("rehab_order_items", "可承接医嘱项目"),
                ("rehab_departments", "执行机构和医疗科室"),
                ("rehab_equipment_types", "可用设备类型（任选其一）"),
            )
        ],
        *[
            dict(
                fieldname=field,
                label=label,
                fieldtype="Check",
                default="0",
                read_only=1,
                hidden=1,
                no_copy=1,
            )
            for field, label in (
                ("rehab_catalog_ready", "治疗目录已迁移"),
                ("rehab_independent_catalog", "独立执行目录"),
            )
        ],
    ]
    return fields


def sync_fields(fields=None):
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    meta = frappe.get_meta(TYPE)
    missing = []
    for field in fields or extensions():
        existing = meta.get_field(field["fieldname"])
        if existing:
            if (
                existing.fieldtype != field["fieldtype"]
                or (existing.options or None) != field.get("options")
                or bool(existing.read_only) != bool(field.get("read_only"))
            ):
                frappe.throw("治疗项目扩展字段存在配置冲突，请核对后升级。")
        else:
            missing.append(field)
    if missing:
        create_custom_fields({TYPE: missing}, update=False)


def install():
    sync_fields()
    migrate()
    sync_menu()


def migrate():
    from rehab.admin_project_api import settings_doc, save_config, SETTINGS
    from rehab.project_equipment import settings_name

    # The readiness marker makes repeat migrations preserve subsequent edits,
    # including deliberate removals of the archived one-to-one relationship.
    for name in frappe.get_all(TYPE, filters={"rehab_catalog_ready": 0}, pluck="name"):
        doc = frappe.get_doc(TYPE, name, for_update=True)
        config = settings_doc(name, lock=True)
        settings = json.loads(config.data_json or "{}") if config else {}
        if not settings.get("departments") and doc.medical_department:
            settings["departments"] = [dict(name=doc.medical_department, default=True)]
        settings.setdefault("requires_therapist", True)
        apply_legacy_settings(doc, settings)
        codes = frappe.get_all(
            "Rehab Order Item", filters={"legacy_therapy_type": name}, pluck="name"
        )
        existing = {row.order_item for row in doc.rehab_order_items}
        for code in codes:
            if code not in existing:
                doc.append("rehab_order_items", dict(order_item=code))
        code = (
            doc.item_code
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{1,39}", doc.item_code or "")
            else "TX-" + uuid4().hex[:12].upper()
        )
        if frappe.db.exists(TYPE, {"rehab_treatment_code": code, "name": ["!=", name]}):
            code = "TX-" + uuid4().hex[:12].upper()
        values = dict(
            rehab_treatment_code=code,
            rehab_catalog_ready=1,
            rehab_display_label=doc.rehab_display_label,
            rehab_category=doc.rehab_category,
            rehab_requires_therapist=doc.rehab_requires_therapist,
            rehab_gap_minutes=doc.rehab_gap_minutes,
        )
        frappe.db.set_value(TYPE, name, values, update_modified=False)
        for field in TABLES:
            for row in doc.get(field):
                row.db_insert()
        # Only compatibility configuration is updated. No order, task, Item,
        # Item Price, role, Custom DocPerm or charge snapshot is rewritten.
        save_config(name, settings_name(name), SETTINGS, project_settings(doc, settings), config)


def sync_menu():
    from frappe.defaults import get_global_default, set_global_default

    # A native custom sidebar can rename or reorder the base section. Place the
    # new entry with its order-catalogue sibling on first integration, then
    # preserve subsequent hospital-authored placement edits.
    repair_custom = not get_global_default("rehab_therapy_catalog_menu_v1")
    targets = [("Sidebar", "Rehab", "items")] if frappe.db.exists("Sidebar", "Rehab") else []
    targets.extend(
        ("Custom Sidebar", name, "sidebar_items")
        for name in frappe.get_all("Custom Sidebar", filters={"module": "Rehab"}, pluck="name")
    )
    previous = {key: frappe.flags.get(key) for key in ("in_migrate", "in_import")}
    frappe.flags.in_migrate = frappe.flags.in_import = True
    try:
        for doctype, name, field in targets:
            doc = frappe.get_doc(doctype, name)
            rows = [dict(row.as_dict()) for row in doc.get(field)]
            original = [dict(row) for row in rows]
            entry = next((row for row in rows if row.get("link_to") == TYPE), None)
            anchor = next((row for row in rows if row.get("link_to") == "Rehab Order Item"), None)
            if doctype == "Custom Sidebar" and anchor and (not entry or repair_custom):
                if entry:
                    rows.remove(entry)
                else:
                    entry = dict(
                        type="Link", label="治疗项目管理", link_type="DocType", link_to=TYPE
                    )
                entry.update(child=anchor.get("child", 1), parent_item=anchor.get("parent_item"))
                rows.insert(rows.index(anchor) + 1, entry)
            elif not entry:
                section = next(
                    (
                        row
                        for row in rows
                        if row.get("type") == "Section Break" and row.get("label") == "基础数据"
                    ),
                    None,
                )
                if not section:
                    section = dict(
                        type="Section Break", label="基础数据", collapsible=1, show_arrow=1
                    )
                    position = rows.index(anchor) if anchor else len(rows)
                    if anchor:
                        preceding = [
                            row for row in rows[:position] if row.get("type") == "Section Break"
                        ]
                        position = rows.index(preceding[-1]) if preceding else position
                    rows.insert(position, section)
                entry = dict(
                    type="Link", label="治疗项目管理", link_type="DocType", link_to=TYPE, child=1
                )
                rows.insert(rows.index(section) + 1, entry)
            elif entry:
                # Preserve any subsequent hospital-authored placement edits.
                if entry.get("label") in (None, "", "Therapy Type", "治疗项目"):
                    entry["label"] = "治疗项目管理"
            for index, row in enumerate(rows, 1):
                row["idx"] = index
            if rows != original:
                doc.set(field, rows)
                doc.save(ignore_permissions=True)
    finally:
        for key, value in previous.items():
            frappe.flags[key] = value
    set_global_default("rehab_therapy_catalog_menu_v1", "1")
