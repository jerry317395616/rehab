"""Integrate therapy teams into the existing rehabilitation basic-data menu."""

import frappe

from rehab.team_catalog import TEAM as SCOPE


def install():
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
            rows = [dict(r.as_dict()) for r in doc.get(field)]
            original = [dict(r) for r in rows]
            entry = next((r for r in rows if r.get("link_to") == SCOPE), None)
            if entry:
                continue
            entry = next((r for r in rows if r.get("label") == "治疗组管理"), None)
            if entry:
                entry.update(
                    type="Link", label="治疗组管理", link_type="DocType", link_to=SCOPE, route=""
                )
            else:
                anchor = next((r for r in rows if r.get("link_to") == "Rehab Staff Project Scope"), None)
                if not anchor:
                    frappe.throw("请先完成人员项目对照菜单安装，再安装治疗组管理。")
                rows.insert(
                    rows.index(anchor) + 1,
                    dict(
                        type="Link",
                        label="治疗组管理",
                        link_type="DocType",
                        link_to=SCOPE,
                        child=anchor.get("child", 1),
                        parent_item=anchor.get("parent_item"),
                    ),
                )
            for index, row in enumerate(rows, 1):
                row["idx"] = index
            if rows != original:
                doc.set(field, rows)
                doc.save(ignore_permissions=True)
    finally:
        for key, value in previous.items():
            frappe.flags[key] = value
