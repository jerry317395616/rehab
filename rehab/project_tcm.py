"""Scoped links between the project directory and the clinical TCM dictionary."""

import json

import frappe

from rehab.admin_policy import RECORD, identifier
from rehab.project_equipment import settings_name
from rehab.protocol_permissions import fields_allowed


CATEGORY = "Rehab TCM Category"
FIELDS = {"company", "category_name", "enabled"}


def visible_categories(names=None, companies=None):
    if not frappe.has_permission(CATEGORY, "read") or not fields_allowed(CATEGORY, FIELDS):
        return {}
    if (names is not None and not names) or (companies is not None and not companies):
        return {}
    if not frappe.has_permission("Company", "read"):
        return {}
    scope = frappe.get_list("Company", filters={"name": ["in", sorted(companies)]} if companies is not None else {},
                            pluck="name", limit_page_length=0)
    if not scope:
        return {}
    filters = {"company": ["in", scope]}
    if names is not None:
        filters["name"] = ["in", sorted(names)]
    return {row.name: row for row in frappe.get_list(CATEGORY, filters=filters,
            fields=["name", *sorted(FIELDS)], order_by="company,category_name,name", limit_page_length=0)}


def configured(projects, lock=False):
    keys = {settings_name(project): project for project in projects}
    if not keys:
        return {}
    rows = frappe.db.sql(
        f"SELECT name, data_json FROM `tab{RECORD}` WHERE name IN %s AND status='Active'"
        + (" LOCK IN SHARE MODE" if lock else ""),
        (tuple(keys),), as_dict=True,
    )
    return {keys[row.name]: json.loads(row.data_json or "{}").get("tcm_categories") or {}
            for row in rows}


def validate_changes(values, existing, therapy_type=None):
    if not isinstance(values, list) or len(values) > 100:
        frappe.throw("中医分类须为列表，最多维护 100 家机构。")
    selected = [identifier(value, "中医分类") for value in values]
    if len(set(selected)) != len(selected):
        frappe.throw("不能重复绑定中医分类。")
    categories = visible_categories(set(selected) | set(existing.values()))
    # Scoped administrators replace only the links they can see.
    result = {company: name for company, name in existing.items() if name not in categories}
    for name in sorted(selected):
        row = categories.get(name)
        if not row:
            frappe.throw("中医分类不在当前机构授权范围内。", frappe.PermissionError)
        if row.company in result:
            frappe.throw("每家机构只能绑定一个中医分类。")
        if existing.get(row.company) != name:
            category = frappe.get_doc(CATEGORY, name, for_update=True)
            if not category.enabled:
                frappe.throw("请选择启用的中医分类。")
            if therapy_type:
                active = frappe.db.sql(
                    """SELECT category FROM `tabRehab Clinical Template`
                        WHERE company=%s AND therapy_type=%s AND kind='TCM' AND status='Published'
                        FOR UPDATE""", (row.company, therapy_type), pluck=True,
                )
                if any(value != name for value in active):
                    frappe.throw("该机构已有不同分类的已发布表单，请先核对表单分类。")
        result[row.company] = name
    return result


def snapshot_label(schema, company):
    name = schema.get("category") if schema.get("kind") == "TCM" else None
    if not name:
        return None
    if schema.get("category_name"):
        return dict(category=name, category_name=schema["category_name"], source="snapshot")
    row = visible_categories({name}, {company}).get(name)
    if not row:
        return None
    return dict(category=name, category_name=row.category_name, source="legacy_dictionary")
