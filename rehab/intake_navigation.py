"""Expose the registration job's clinical forms through the configured Rehab sidebar."""
from hashlib import sha256

SOURCES = {"Rehab Patient Registration": "Patient", "Rehab Patient Visits": "Patient Encounter"}


def report_enabled(name, roles):
    import frappe

    report = frappe.db.get_value("Report", name, ["name", "disabled"], as_dict=True)
    if not report or report.disabled:
        return False
    custom = frappe.db.get_value("Custom Role", {"report": name}, "name")
    restricted = set(frappe.get_all("Has Role", filters={
        "parent": custom or name, "parenttype": "Custom Role" if custom else "Report"
    }, pluck="role"))
    return not restricted or bool(roles & restricted)


def add_forms(module):
    import frappe
    from rehab import charge_access as access
    from rehab.job_permissions import BOOKING
    from rehab.role_catalog import PHYSICIAN

    roles = set(frappe.get_roles())
    if not {BOOKING, PHYSICIAN}.intersection(roles, access.roles()):
        return
    known = {i["target"]["name"] for i in module["items"] if i.get("target")}
    if set(SOURCES).issubset(known) or not access.can("Patient", "read") or not access.fields("Patient", ("patient_name",)):
        return
    from frappe.desk.doctype.custom_sidebar.custom_sidebar import merged_arrangement
    from frappe.desk.doctype.sidebar.sidebar import SidebarContext, filter_sidebar_items
    from ione_core.navigation import sidebar_navigation
    from rehab.patient_visit_console import readable

    missing = {name for name, dt in SOURCES.items() if name not in known and dt not in known
               and (dt == "Patient" or readable(dt)) and report_enabled(name, roles)}
    if not missing:
        return
    ctx = SidebarContext.for_modules([module["name"]], frappe.session.user)
    for shell, base in ctx.bases.items():
        if base.module != module["name"]:
            continue
        # Read site/user placement, including hidden rows. Only the two separately
        # authorized form links are projected; no report execution is granted.
        base_items = filter_sidebar_items(base.rows, ctx.perm_ctx, check_permission=False)
        arranged, _ = merged_arrangement(base_items, ctx.layers.get(base.module, []))
        new_items = {}
        for row in arranged:
            report = row.get("link_to")
            if (row.get("type") != "Link" or row.get("link_type") != "Report" or report not in missing
                    or row.get("filters") or row.get("route_options") or row.get("route")):
                continue
            key = sha256(row["key"].encode()).hexdigest()
            new_items[key] = {"id": key, "title": row.get("label") or report,
                              "target": {"type": "DocType", "name": SOURCES[report]}}
            missing.remove(report)
        if new_items:
            add_nodes(module, sidebar_navigation(arranged, shell), new_items)


def add_nodes(module, arranged, additions):
    """Place approved entries next to the same visible siblings as in the native arrangement."""
    def merge(current, ordered):
        by_key = {node["key"]: node for node in current}
        for index, node in enumerate(ordered):
            existing = by_key.get(node["key"])
            if node["type"] == "section":
                children = list(existing["children"]) if existing else []
                merge(children, node["children"])
                if existing:
                    existing["children"] = children
                    continue
                if not children:
                    continue
                node = dict(node, children=children)
            elif existing or node.get("id") not in additions:
                continue
            following = next((by_key[row["key"]] for row in ordered[index+1:] if row["key"] in by_key), None)
            current.insert(current.index(following) if following else len(current), node)
            by_key[node["key"]] = node
    merge(module["navigation"], arranged)
    module["items"].extend(additions.values())
