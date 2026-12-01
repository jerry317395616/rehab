"""Idempotent additive schema integration; never grants existing roles new business rights."""

import json

import frappe


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    from rehab import charge_item_codes

    charge_item_codes.install()
    repair_order_item_permissions()
    extensions = {
        "Item": [
            dict(
                fieldname="rehab_charge_managed",
                label="康复收费目录统一维护",
                fieldtype="Check",
                default="0",
                read_only=1,
                hidden=1,
                no_copy=1,
            )
        ],
        "Rehab Order": [
            dict(
                fieldname="rehab_order_item",
                label="康复医嘱项目",
                fieldtype="Link",
                options="Rehab Order Item",
                insert_after="therapy_type",
            ),
            *[
                dict(
                    fieldname=name,
                    label=label,
                    fieldtype=kind,
                    options=option,
                    read_only=1,
                    hidden=1,
                    no_copy=1,
                )
                for name, label, kind, option in (
                    ("rehab_charge_scheme", "收费关联方案版本", "Link", "Rehab Charge Scheme"),
                    ("rehab_charge_snapshot", "医嘱收费关联快照", "Code", "JSON"),
                    ("rehab_charge_digest", "医嘱收费关联摘要", "Data", None),
                    ("rehab_charge_items", "医嘱收费冻结明细", "Table", "Rehab Order Item Charge"),
                )
            ],
        ],
        "Sales Invoice Item": [
            dict(
                fieldname=name, label=label, fieldtype=kind, options=option, read_only=1, no_copy=1
            )
            for name, label, kind, option in (
                ("rehab_charge_scheme", "收费关联方案版本", "Link", "Rehab Charge Scheme"),
                ("rehab_charge_line", "收费关联明细标识", "Data", None),
                ("rehab_charge_price", "收费目录价格来源", "Link", "Item Price"),
            )
        ],
    }
    missing = {}
    for doctype, rows in extensions.items():
        meta = frappe.get_meta(doctype)
        for row in rows:
            existing = meta.get_field(row["fieldname"])
            if existing:
                if (
                    existing.fieldtype != row["fieldtype"]
                    or bool(existing.read_only) != bool(row.get("read_only"))
                    or (existing.options or None) != row.get("options")
                ):
                    frappe.throw("康复收费扩展字段存在类型或权限配置冲突。")
            else:
                missing.setdefault(doctype, []).append(row)
    if missing:
        create_custom_fields(missing, update=False)
    archive_order_item_therapy()
    migrate_order_catalogue()
    enable_direct_catalogue()
    sync_direct_menu()


def repair_order_item_permissions():
    """Remove invalid submit grants without resetting site-authored role rules."""
    doctype = "Rehab Order Item"
    if not frappe.db.exists("DocType", doctype) or frappe.db.get_value(
        "DocType", doctype, "is_submittable"
    ):
        return []

    from frappe.core.doctype.custom_docperm.custom_docperm import update_custom_docperm
    from frappe.core.doctype.doctype.doctype import clear_permissions_cache

    changed = []
    for kind in ("DocPerm", "Custom DocPerm"):
        rows = frappe.qb.get_query(
            kind,
            filters={"parent": doctype, "submit": 1},
            fields=["name"],
            order_by="name",
            for_update=True,
            ignore_permissions=True,
        ).run(as_dict=True)
        for row in rows:
            name = row.name
            if kind == "Custom DocPerm":
                # Native saving retains permission logs and the installed
                # cross-worker cache invalidation hooks for custom role rules.
                update_custom_docperm(name, {"submit": 0})
            else:
                frappe.db.set_value(kind, name, "submit", 0, update_modified=False)
            changed.append({"doctype": kind, "name": name})
    if changed:
        clear_permissions_cache(doctype)
    return changed


def sync_legacy(doc):
    """Preserve the old editor as a projection of the native-permission master."""
    if not frappe.db.exists("DocType", "Rehab Order Item"):
        return
    values = json.loads(doc.data_json or "{}")
    name = frappe.db.get_value("Rehab Order Item", {"source_legacy_id": doc.name}, "name")
    target = (
        frappe.get_doc("Rehab Order Item", name) if name else frappe.new_doc("Rehab Order Item")
    )
    target.update(
        dict(
            code=values.get("code"),
            item_name=doc.title,
            order_term=values.get("order_term") or "",
            default_sessions=values.get("sessions") or 1,
            description=values.get("description") or "",
            disabled=int(doc.status != "Active"),
        )
    )
    if target.is_new():
        target.source_legacy_id = doc.name
        target.legacy_therapy_type = values.get("therapy_type")
    prior = frappe.flags.get("rehab_charge_legacy_sync")
    frappe.flags.rehab_charge_legacy_sync = True
    try:
        target.save()
    finally:
        frappe.flags.rehab_charge_legacy_sync = prior


def migrate_order_catalogue():
    from rehab.admin_policy import RECORD

    if not frappe.db.exists("DocType", "Rehab Order Item"):
        return
    # Source metadata only; signed orders, users and permissions are not rewritten.
    rows = frappe.get_all(
        RECORD,
        filters={
            "module_code": "03",
            "kind": "order_item",
            "status": ["in", ["Active", "Disabled"]],
        },
        fields=["name", "title", "data_json", "status"],
    )
    prior = frappe.flags.get("rehab_charge_catalog_migration")
    frappe.flags.rehab_charge_catalog_migration = True
    try:
        for source in rows:
            if frappe.db.exists("Rehab Order Item", {"source_legacy_id": source.name}):
                continue
            values = json.loads(source.data_json or "{}")
            code = values.get("code")
            if not code or frappe.db.exists("Rehab Order Item", code):
                frappe.throw("原医嘱项目编码缺失或冲突，请先核实后升级。")
            doc = frappe.get_doc(
                dict(
                    doctype="Rehab Order Item",
                    code=code,
                    item_name=source.title,
                    legacy_therapy_type=values.get("therapy_type"),
                    order_term=values.get("order_term") or "",
                    default_sessions=values.get("sessions") or 1,
                    description=values.get("description") or "",
                    disabled=int(source.status != "Active"),
                    source_legacy_id=source.name,
                )
            )
            doc.insert()
    finally:
        frappe.flags.rehab_charge_catalog_migration = prior


def enable_direct_catalogue():
    # Keep site-authored legacy schemes and their date/company rules. Adopting
    # direct children is explicit for such masters. Empty masters need no scheme.
    frappe.db.sql("""update `tabRehab Order Item` p set p.use_direct_charges=1
        where coalesce(p.use_direct_charges,0)=0 and not exists
        (select 1 from `tabRehab Charge Scheme` s where s.order_item=p.name)""")


def sync_direct_menu():
    """Merge only our two catalogue entries, preserving native sidebar edits."""
    targets = [("Sidebar", "Rehab", "items")] if frappe.db.exists("Sidebar", "Rehab") else []
    if frappe.db.exists("DocType", "Custom Sidebar"):
        targets.extend(
            ("Custom Sidebar", name, "sidebar_items")
            for name in frappe.get_all(
                "Custom Sidebar",
                filters={"module": "Rehab"},
                pluck="name",
            )
        )
    prior = {key: frappe.flags.get(key) for key in ("in_migrate", "in_import")}
    frappe.flags.in_migrate = frappe.flags.in_import = True
    try:
        for doctype, name, field in targets:
            doc = frappe.get_doc(doctype, name)
            original = [dict(row.as_dict()) for row in doc.get(field)]
            result = [
                dict(row)
                for row in original
                if not (
                    row.get("link_to") == "Rehab Charge Scheme"
                    and row.get("label") == "医嘱收费关联方案"
                )
            ]
            master = next(
                (
                    row
                    for row in result
                    if row.get("link_type") == "DocType"
                    and row.get("link_to") == "Rehab Order Item"
                ),
                None,
            )
            anchor = next(
                (
                    row
                    for row in result
                    if row.get("link_type") == "Report"
                    and row.get("link_to") == "Rehab Charge Catalog"
                ),
                None,
            )
            if master:
                if master.get("label") == "康复医嘱项目":
                    master["label"] = "医嘱项目管理"
                preceding = [
                    row
                    for row in result[: result.index(master)]
                    if row.get("type") == "Section Break"
                ]
                if anchor and preceding and preceding[-1].get("label") == "系统管理":
                    result.remove(master)
                    result.insert(result.index(anchor) + 1, master)
            for index, row in enumerate(result, 1):
                row["idx"] = index
            if result != original:
                doc.set(field, result)
                doc.save(ignore_permissions=True)
    finally:
        for key, value in prior.items():
            frappe.flags[key] = value


def archive_order_item_therapy():
    """Retain old execution provenance without linking new catalogue records."""
    if frappe.db.has_column("Rehab Order Item", "therapy_type"):
        frappe.db.sql("""update `tabRehab Order Item` set legacy_therapy_type=therapy_type
            where coalesce(legacy_therapy_type,'')='' and coalesce(therapy_type,'')!=''""")
