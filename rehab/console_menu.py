"""Business navigation enabled in the new console, independent of authorization."""
import json
from pathlib import Path


def definition():
    return json.loads(Path(__file__).with_name('setup_defaults').joinpath('console_menu.json').read_text(encoding='utf-8'))


def filter_sidebars(sidebars):
    # Keep native site/user arrangement, names and order. This is only the app's
    # feature availability boundary; Ione applies the existing permission policy.
    allowed = {(item['link_type'], item['link_to'])
               for section in definition()['sections'] for item in section['items']}
    result = {}
    changed = False
    for shell, sidebar in sidebars.items():
        if sidebar.get('app') != 'rehab':
            result[shell] = sidebar
            continue
        rows = [row for row in sidebar.get('items', [])
                if row.get('type') in ('Section Break', 'Spacer')
                or (row.get('link_type'), row.get('link_to')) in allowed]
        # A native section owns child rows until the next Section Break; root
        # entries do not end that section. Preserve that exact state machine.
        section = None
        populated = set()
        for index, row in enumerate(rows):
            if row.get('type') == 'Section Break':
                section = index
            elif section is not None and row.get('child') and row.get('type') != 'Spacer':
                populated.add(section)
        rows = [row for index, row in enumerate(rows)
                if row.get('type') != 'Section Break' or index in populated]
        if rows == sidebar.get('items', []):
            result[shell] = sidebar
            continue
        changed = True
        if any(row.get('type') == 'Link' for row in rows):
            result[shell] = {**sidebar, 'items': rows}
    return result if changed else sidebars


def install():
    import frappe

    if 'ione_core' not in frappe.get_installed_apps():
        return
    from ione_core.sidebar_defaults import install as install_defaults
    config = definition()
    install_defaults(config['module'], config['sections'], config['version'], label=config['label'])
    install_booking(config["module"])


def install_booking(module):
    """Extend existing site menus while retaining their arrangement."""
    import frappe
    from frappe.desk.doctype.custom_sidebar.custom_sidebar import get_customization, save_site_sidebar

    marker = "rehab.console_menu.treatment_booking:v1"
    if frappe.db.exists("Patch Log", {"patch": marker}):
        return
    current = get_customization(module, None)
    if not current:
        return
    sidebar = frappe.get_doc("Custom Sidebar", current.name)
    rows = [row.as_dict() for row in sidebar.sidebar_items]
    booking = next((row for row in rows if row.get("link_type") == "DocType"
                    and row.get("link_to") == "Rehab Treatment Task"
                    and not row.get("route") and not row.get("filters") and not row.get("route_options")), None)
    dispatch = next((row for row in rows if row.get("link_to") == "Rehab Team Dispatch Item"
                     and not row.get("hidden")), None)
    if not dispatch:
        return
    if not booking or booking.get("hidden"):
        if booking:
            rows.remove(booking)
        item = {**(booking or {}), "type": "Link", "label": "治疗预约", "link_type": "DocType",
                "link_to": "Rehab Treatment Task", "child": dispatch.get("child"), "hidden": 0}
        item.setdefault("added", 1)
        rows.insert(rows.index(dispatch) + 1, item)
        save_site_sidebar(module, items=rows, label=sidebar.get("label"))
    frappe.get_doc({"doctype": "Patch Log", "patch": marker}).insert(ignore_permissions=True)
