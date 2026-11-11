"""Merge the equipment entry and backfill identity without rewriting clinical facts."""

from rehab.assessment_rules import digest

import frappe


def install():
    from rehab.equipment_console import RESOURCE, IDENTITY, mutex
    from rehab import operations_v13_store as S

    if not frappe.db.has_column(RESOURCE, "equipment_code_key"):
        return
    mutex()
    for row in frappe.get_all(
        RESOURCE,
        filters={"resource_type": "Equipment"},
        fields=["name", "company", "department", "display_label", *IDENTITY],
    ):
        values = {}
        sources = frappe.get_all(
            S.RECORD,
            filters={"kind": "Intake", "source_type": RESOURCE, "source_name": row.name},
            pluck="name",
        )
        for name in sources:
            source = frappe.get_doc(S.RECORD, name)
            body = S.value(source)
            if (source.company, source.department) != (row.company, row.department):
                frappe.throw("设备入库归属不一致，请核对后升级。")
            for field, key in zip(IDENTITY, ("vendor", "model", "serial", "identifier")):
                if not row.get(field) and body.get(key):
                    values[field] = body[key]
        for source, key in (
            ("display_label", "equipment_code_key"),
            ("equipment_serial", "equipment_serial_key"),
            ("equipment_identifier", "equipment_identifier_key"),
        ):
            value = values.get(source, row.get(source))
            values[key] = digest(value.casefold()) if value else None
        frappe.db.set_value(RESOURCE, row.name, values, update_modified=False)
    sync_menu()


def sync_menu():
    targets = [("Sidebar", "Rehab", "items")] if frappe.db.exists("Sidebar", "Rehab") else []
    targets.extend(
        ("Custom Sidebar", name, "sidebar_items")
        for name in frappe.get_all("Custom Sidebar", filters={"module": "Rehab"}, pluck="name")
    )
    prior = {key: frappe.flags.get(key) for key in ("in_migrate", "in_import")}
    frappe.flags.in_migrate = frappe.flags.in_import = True
    try:
        for doctype, name, field in targets:
            doc = frappe.get_doc(doctype, name)
            rows = [dict(row.as_dict()) for row in doc.get(field)]
            original = [dict(row) for row in rows]
            anchor = next(
                (
                    row
                    for row in rows
                    if row.get("link_to") in ("rehab-equipment", "Rehab Equipment Catalog")
                ),
                None,
            )
            if not anchor:
                continue
            anchor.update(link_type="Report", link_to="Rehab Equipment Catalog")
            if not any(row.get("link_to") == "Rehab Equipment Type" for row in rows):
                rows.insert(
                    rows.index(anchor) + 1,
                    dict(
                        type="Link",
                        label="设备类型",
                        link_type="DocType",
                        link_to="Rehab Equipment Type",
                        parent_item=anchor.get("parent_item"),
                        child=anchor.get("child", 0),
                    ),
                )
            last = next((row for row in rows if row.get("link_to") == "Rehab Equipment Type"), anchor)
            for target, label in (("Rehab Equipment Plan", "巡检计划"), ("Rehab Equipment Inspection", "巡检记录")):
                existing = next((row for row in rows if row.get("link_type") == "DocType" and row.get("link_to") == target), None)
                if existing:
                    last = existing
                    continue
                entry = dict(type="Link", label=label, link_type="DocType", link_to=target,
                             parent_item=anchor.get("parent_item"), child=anchor.get("child", 0))
                rows.insert(rows.index(last)+1, entry)
                last = entry
            for index, row in enumerate(rows, 1):
                row["idx"] = index
            if rows != original:
                doc.set(field, rows)
                doc.save(ignore_permissions=True)
    finally:
        for key, value in prior.items():
            frappe.flags[key] = value
