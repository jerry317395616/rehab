"""Stable Item identifiers and optional hospital catalogue references."""

import re

import frappe
from frappe.model.naming import NamingSeries

SERIES = "SF-.######"
EXTERNAL_CODES = {"rehab_his_code": "HIS 项目编码", "rehab_insurance_code": "医保目录编码"}


EXTERNAL_CODES.update(
    {
        "rehab_national_code": "国家医疗服务价格项目编码",
        "rehab_local_code": "地方医疗服务价格项目编码",
        "rehab_policy_title": "价格政策文件名称",
        "rehab_policy_number": "价格政策文号",
    }
)


def install_fields():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    meta = frappe.get_meta("Item")
    missing = []
    for field, label in EXTERNAL_CODES.items():
        existing = meta.get_field(field)
        if existing and existing.fieldtype != "Data":
            frappe.throw(f"{label}已有字段，字段类型须为 Data。")
        if not existing:
            missing.append(dict(fieldname=field, label=label, fieldtype="Data", no_copy=1))
    if missing:
        create_custom_fields({"Item": missing}, update=False)


def install():
    install_fields()
    series = NamingSeries(SERIES)
    prefix = series.get_prefix()
    if frappe.db.get_value("Series", prefix, "current", order_by="name", for_update=True) is None:
        existing_codes = frappe.get_all(
            "Item", filters={"name": ["like", prefix + "______"]}, pluck="name"
        )
        highest = max(
            (int(code[-6:]) for code in existing_codes if re.fullmatch(r"SF-[0-9]{6}", code, re.I)),
            default=0,
        )
        series.update_counter(highest)


def next_code(doc):
    series = NamingSeries(SERIES)
    while True:
        code = series.generate_next_name(doc)
        if len(code) != len("SF-000001"):
            frappe.throw("收费项目六位编号已用尽，请联系管理员。")
        # An Item imported through ERPNext can already own the next identifier.
        if not frappe.db.exists("Item", code):
            return code
