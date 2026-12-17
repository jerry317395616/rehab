"""Clinical extensions to an ERPNext Company. Never replace a native company identifier."""

import json

import frappe
from frappe.model.naming import make_autoname
from rehab import charge_access as A

PROFILE = "Rehab Organization Profile"
SETTINGS = "Rehab Organization Settings"
CHANGE = "Rehab Organization Change"
DEFAULTS = dict(enabled=1, booking_step=15, expiry_days=30, default_medical="")
PROFILE_KEYS = (
    "category",
    "grade",
    "director",
    "address",
    "credit_code",
    "license_no",
    "valid_until",
    "insurance_code",
    "logo",
)
NATIVE = dict(
    company_name="机构名称",
    abbr="机构简称",
    country="国家/地区",
    is_group="机构类型",
    parent_company="上级机构",
    phone_no="联系电话",
    email="电子邮箱",
    website="机构网站",
    default_currency="默认币种",
    valuation_method="库存计价方式",
    tax_id="税号",
)
LABELS = dict(
    **NATIVE,
    category="医疗机构类别",
    grade="医院等级",
    director="机构负责人",
    address="机构地址",
    credit_code="统一社会信用代码",
    license_no="执业许可证号",
    valid_until="许可证有效期",
    insurance_code="医保定点机构编码",
    logo="机构标识",
    enabled="康复业务",
    booking_step="预约建议间隔",
    expiry_days="到期提醒天数",
    default_medical="推荐医疗科室",
)


def installed():
    return all(frappe.db.table_exists(k) for k in (PROFILE, SETTINGS, CHANGE))


def record(code, operation, reason, changes):
    frappe.get_doc(
        dict(
            doctype=CHANGE,
            name=frappe.generate_hash(length=24),
            org_code=code,
            operation=operation,
            change_reason=reason,
            diff_json=json.dumps(changes, ensure_ascii=False, default=str),
        )
    ).db_insert()


def ensure(company):
    code = frappe.db.get_value(PROFILE, {"company": company}, "name", for_update=True)
    if not code:
        code = make_autoname("JG-.#####")
        frappe.get_doc(
            dict(doctype=PROFILE, name=code, company=company, profile_json="{}")
        ).db_insert()
    if not frappe.db.exists(SETTINGS, code):
        frappe.get_doc(
            dict(doctype=SETTINGS, name=code, company=company, settings_json="{}")
        ).db_insert()
    return code


def install():
    if not installed():
        return
    for name in frappe.get_all("Company", order_by="creation asc,name asc", pluck="name"):
        ensure(name)


def snapshot(company, lock=False):
    doc = frappe.db.get_value(
        PROFILE,
        {"company": company},
        ["name", "profile_json", "modified"],
        as_dict=True,
        for_update=lock,
    )
    settings = frappe.db.get_value(
        SETTINGS, {"company": company}, ["settings_json", "modified"], as_dict=True, for_update=lock
    )
    return dict(
        code=doc.name if doc else "",
        profile=json.loads(doc.profile_json) if doc else {},
        settings={**DEFAULTS, **(json.loads(settings.settings_json) if settings else {})},
        revision=[str(doc.modified) if doc else "", str(settings.modified) if settings else ""],
    )


def settings_for(company, lock=False):
    if not company or not frappe.db.table_exists(SETTINGS):
        return DEFAULTS.copy()
    row = frappe.db.get_value(SETTINGS, {"company": company}, "settings_json", for_update=lock)
    return {**DEFAULTS, **json.loads(row or "{}")}


def require_enabled(company, lock=False):
    if not settings_for(company, lock)["enabled"]:
        A.fail("该机构已暂停新增康复业务，请联系机构管理员。")


def guard(doc, method=None):
    # Stop new intake only. Previously admitted patients can finish ongoing care.
    if doc.is_new() and doc.get("company"):
        require_enabled(doc.company, True)


def inserted(doc, method=None):
    if installed():
        record(
            ensure(doc.name),
            "建立机构档案",
            "创建机构",
            [dict(key="company_name", before="", after=doc.name)],
        )


def renamed(doc, method, old, new, merge=False, *args, **kwargs):
    if not installed():
        return
    code = frappe.db.get_value(PROFILE, {"company": old}, "name", for_update=True)
    if not code:
        return
    if merge:
        A.fail("机构已存在医疗档案，合并前请先核对机构档案。")
    for dt in (PROFILE, SETTINGS):
        frappe.db.set_value(dt, code, "company", new)
    record(
        code, "机构重命名", "原生机构名称变更", [dict(key="company_name", before=old, after=new)]
    )


def removed(doc, method=None):
    if not installed():
        return
    code = frappe.db.get_value(PROFILE, {"company": doc.name}, "name", for_update=True)
    if code:
        record(
            code,
            "移除机构",
            "原生机构已删除",
            [dict(key="company_name", before=doc.name, after="")],
        )
        for dt in (SETTINGS, PROFILE):
            frappe.db.delete(dt, {"name": code})
