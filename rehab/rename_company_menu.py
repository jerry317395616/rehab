"""Update the original Company menu label on sites with saved Rehab sidebars."""

import frappe


def execute():
    if not frappe.db.exists("DocType", "Custom Sidebar"):
        return
    from frappe.desk.doctype.custom_sidebar.custom_sidebar import forget_layers

    layers = frappe.get_all("Custom Sidebar", filters={"module": "Rehab"}, fields=["name", "user"])
    if not layers:
        return
    filters = {
        "parenttype": "Custom Sidebar", "parentfield": "sidebar_items",
        "parent": ["in", [layer.name for layer in layers]],
        "link_type": "DocType", "link_to": "Company", "label": "公司管理",
    }
    affected = set(frappe.get_all("Sidebar Item", filters=filters, pluck="parent"))
    if affected:
        frappe.db.set_value("Sidebar Item", filters, "label", "机构管理", update_modified=False)
        forget_layers([layer for layer in layers if layer.name in affected])
