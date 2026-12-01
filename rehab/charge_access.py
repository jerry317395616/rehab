"""Native permissions shared by the console's rehabilitation charge maintenance."""

import json
from decimal import Decimal, InvalidOperation

import frappe
from frappe.database.query import Engine


class ReadQuery(Engine):
    def requires_owner_constraint(self, permissions):
        return bool(permissions.get("read") and "read" in (permissions.get("if_owner") or {}))


def fail(message, kind=None):
    frappe.throw(message, kind or frappe.ValidationError)


def staff():
    if frappe.session.user == "Guest":
        fail("请先登录医院账号。", frappe.AuthenticationError)
    user = frappe.db.get_value("User", frappe.session.user, ["enabled", "user_type"], as_dict=True)
    if not user or not user.enabled or user.user_type != "System User":
        fail("当前账号不能访问收费管理。", frappe.PermissionError)


def roles():
    from frappe.permissions import AUTOMATIC_ROLES

    result = set(frappe.get_roles()) - set(AUTOMATIC_ROLES)
    if result:
        result -= set(
            frappe.get_all(
                "Role", filters={"name": ["in", list(result)], "disabled": 1}, pluck="name"
            )
        )
    return result


def can(doctype, right, doc=None):
    staff()
    if frappe.session.user == "Administrator":
        return bool(frappe.has_permission(doctype, right, doc=doc))
    active = roles()
    explicit = any(
        row.role in active and not row.permlevel and row.get(right)
        for row in frappe.get_meta(doctype).permissions
    )
    return explicit and bool(frappe.has_permission(doctype, right, doc=doc))


def require(doctype, right, doc=None):
    if not can(doctype, right, doc):
        fail("当前账号没有执行此操作的权限。", frappe.PermissionError)


def fields(doctype, names, right="read", parent=None):
    meta = frappe.get_meta(doctype)
    levels = set((frappe.get_meta(parent) if parent else meta).get_permlevel_access(right))
    masked = {row.fieldname for row in meta.get_masked_fields()}
    return [
        name
        for name in names
        if name not in masked
        and meta.get_field(name)
        and (frappe.session.user == "Administrator" or meta.get_field(name).permlevel in levels)
        and (right == "read" or not meta.get_field(name).read_only)
    ]


def query(doctype, **kwargs):
    return (
        ReadQuery()
        .get_query(table=doctype, ignore_permissions=False, db_query_compat=True, **kwargs)
        .run(as_dict=True)
    )


def checked(doctype, name, right="read", lock=False):
    require(doctype, "read")
    name = text(name)
    if not query(doctype, fields=["name"], filters={"name": name}, limit=1):
        fail("当前账号无权访问此记录。", frappe.PermissionError)
    doc = frappe.get_doc(doctype, name, for_update=lock)
    require(doctype, right, doc)
    if doctype == "Therapy Session":
        from rehab.execution_charge_scope import check_session
        check_session(doc)
    return doc


def version(doc, modified):
    if str(doc.modified) != modified:
        fail("记录已经变化，请重新加载后操作。", frappe.TimestampMismatchError)


def payload(data, allowed):
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError, TypeError:
            fail("提交的数据格式无效。")
    if not isinstance(data, dict) or set(data) - set(allowed):
        fail("提交包含不支持的字段。", frappe.PermissionError)
    return data


def text(value, maximum=140, empty=False):
    if value in (None, "") and empty:
        return ""
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > maximum
        or any(ord(c) < 32 for c in value)
    ):
        fail("文本不能为空、超长或包含控制字符。")
    return value.strip()


def number(value, positive=False):
    if isinstance(value, bool):
        fail("数值格式无效。")
    try:
        result = Decimal(str(value))
    except InvalidOperation, ValueError, TypeError:
        fail("数值格式无效。")
    if (
        not result.is_finite()
        or result < 0
        or result > Decimal("100000000000")
        or (positive and not result)
    ):
        fail("数值须在允许的非负范围内。")
    return result


def integer(value, low=1, high=100):
    try:
        result = int(str(value))
    except ValueError, TypeError:
        fail("分页或筛选参数无效。")
    if not low <= result <= high:
        fail("分页或筛选参数超出范围。")
    return result


def switch(value):
    if type(value) not in (bool, int) or value not in (0, 1):
        fail("开关值无效。")
    return int(value)


def like(value, maximum=120):
    value = text(value, maximum, empty=True)
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def no_store(value):
    frappe.local.response_headers["Cache-Control"] = "private, no-store"
    return value


def link_options(doctype, keyword="", reference="Item", field=None, exact=False):
    from frappe.desk.search import search_link

    keyword = text(keyword, 140 if exact else 120, empty=not exact)
    return search_link(
        doctype,
        "" if exact else keyword,
        filters={"name": keyword} if exact else None,
        reference_doctype=reference,
        link_fieldname=field,
        page_length=1 if exact else 30,
    )


def validate_link(doctype, name, reference, field):
    name = text(name)
    if not any(
        row["value"] == name for row in link_options(doctype, name, reference, field, exact=True)
    ):
        fail("关联选项不在当前账号允许的范围内。", frappe.PermissionError)
    return name


def linked(doc):
    from frappe.model.delete_doc import (
        get_linked_docs,
        get_dynamic_linked_docs,
        LinkedDocumentsOverflow,
    )

    try:
        return bool(get_linked_docs(doc, limit=1) or get_dynamic_linked_docs(doc, limit=1))
    except LinkedDocumentsOverflow:
        return True


def audit(doc, action, detail=""):
    from html import escape

    doc.add_comment("Edit", escape(action + ("：" + detail if detail else "")))
