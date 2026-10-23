"""Permission-aware defaults for Rehab's transient desk navigation."""

import json

import frappe


REPORT_NAME = "Planned vs Actual Therapy Session"


def _empty_filters(value):
    if value is None or value == []:
        return True
    if not isinstance(value, str):
        return False
    if not value.strip():
        return True
    try:
        return json.loads(value) == []
    except (TypeError, ValueError):
        return False


def add_report_defaults(bootinfo):
    """Default the native report's company only in this user's Rehab boot payload."""
    sidebar = (bootinfo.get("module_sidebars") or {}).get("Rehab") or {}
    items = [
        row for row in sidebar.get("items", [])
        if row.get("type") == "Link" and row.get("link_type") == "Report"
        and row.get("link_to") == REPORT_NAME and _empty_filters(row.get("filters"))
    ]
    if not items:
        return
    company = frappe.defaults.get_user_default("Company")
    if not isinstance(company, str) or not company.strip():
        return
    try:
        visible = frappe.get_list(
            "Company", filters={"name": company}, fields=["name"], limit_page_length=1,
        )
    except frappe.PermissionError:
        return
    if not any(row.get("name") == company for row in visible):
        return
    filters = json.dumps([["Therapy Plan", "company", "=", company]], ensure_ascii=False)
    for row in items:
        row["filters"] = filters
