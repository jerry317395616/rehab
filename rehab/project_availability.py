"""Availability for new rehabilitation choices, separate from ERP item status."""

from collections import Counter

import frappe
from frappe.utils import cint

TYPE = "Therapy Type"
FIELD = "rehab_catalog_disabled"
PACKAGE = "Therapy Plan Template"


def install():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    existing = frappe.get_meta(TYPE).get_field(FIELD)
    if existing:
        if existing.fieldtype != "Check" or not existing.read_only or not existing.no_copy:
            frappe.throw("治疗项目的康复目录状态扩展字段存在冲突。")
        return
    create_custom_fields({TYPE: [dict(fieldname=FIELD, label="康复目录已停用", fieldtype="Check",
                                     default="0", read_only=1, hidden=1, no_copy=1, insert_after="disabled")]},
                         update=False)


def active_filters(**extra):
    return {**extra, "disabled": 0, FIELD: 0}


def enabled(doc):
    return not (cint(doc.get("disabled")) or cint(doc.get(FIELD)))


def unavailable(names, lock=False):
    names = {name for name in names if name}
    if not names:
        return set()
    rows = frappe.db.sql(
        f"SELECT name, disabled, {FIELD} FROM `tabTherapy Type` WHERE name IN %s ORDER BY name"
        + (" LOCK IN SHARE MODE" if lock else ""), (tuple(sorted(names)),), as_dict=True,
    )
    return names - {row.name for row in rows if enabled(row)}


def require_active(names, lock=False):
    if unavailable(names, lock=lock):
        frappe.throw("所选治疗项目已停用或不存在，不能用于新的业务。")


def protect_flag(doc, method=None):
    from rehab.therapy_catalog import is_writing
    if is_writing():
        return
    old = doc.get_doc_before_save()
    if cint(doc.get(FIELD)) != (cint(old.get(FIELD)) if old else 0):
        frappe.throw("请在康复治疗项目管理中变更目录状态。", frappe.PermissionError)


def validate_native_package(doc, method=None):
    field = "therapy_types" if doc.doctype == PACKAGE else "therapy_plan_details"
    old = doc.get_doc_before_save()
    before = Counter(row.therapy_type for row in old.get(field) or []) if old else Counter()
    after = Counter(row.therapy_type for row in doc.get(field) or [])
    names = set(after - before)
    if doc.doctype == "Therapy Plan" and doc.therapy_plan_template and (
        not old or old.therapy_plan_template != doc.therapy_plan_template
    ):
        package = frappe.get_doc(PACKAGE, doc.therapy_plan_template)
        package.check_permission("read")
        names.update(row.therapy_type for row in package.therapy_types)
    require_active(names, lock=True)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def package_link(doctype, txt, searchfield, start, page_len, filters=None):
    if doctype != PACKAGE:
        frappe.throw("治疗套餐查询类型无效。", frappe.PermissionError)
    blocked = frappe.db.sql(
        f"""SELECT DISTINCT d.parent FROM `tabTherapy Plan Template Detail` d
            LEFT JOIN `tabTherapy Type` t ON t.name=d.therapy_type
            WHERE d.parenttype=%s AND (t.name IS NULL OR t.disabled=1 OR t.{FIELD}=1)""",
        PACKAGE, pluck=True,
    )
    term = str(txt or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    criteria = {"name": ["not in", blocked]} if blocked else {}
    return frappe.get_list(PACKAGE, filters=criteria, or_filters=[["name", "like", "%" + term + "%"],
                           ["item_name", "like", "%" + term + "%"]],
                           fields=["name", "item_name"], order_by="name",
                           limit_start=max(0, cint(start)), limit_page_length=min(50, max(1, cint(page_len))),
                           as_list=True)
