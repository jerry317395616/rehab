"""Submitted, versioned multi-charge mappings owned by an order catalogue item."""

import hashlib
import json
import secrets

import frappe
from frappe.model.document import Document
from frappe.utils import today

from rehab import charge_access as A
from rehab.charge_catalog_api import item, mark_managed
from rehab.charge_price_api import day

DOCTYPE = "Rehab Charge Scheme"
LINE_FIELDS = ("item_code", "uom", "default_qty", "quantity_mode", "requirement", "enabled")


def can_edit(doc):
    return A.can(DOCTYPE, "write", doc) and (not doc.docstatus or A.can(DOCTYPE, "submit", doc))


def definition(doc):
    return {
        "order_item": doc.order_item,
        "therapy_type": doc.therapy_type,
        "company": doc.company,
        "version": doc.version,
        "lines": [
            dict(
                key=row.line_key,
                item_code=row.item_code,
                uom=row.uom,
                default_qty=str(A.number(row.default_qty, True).normalize()),
                quantity_mode=row.quantity_mode,
                requirement=row.requirement,
                enabled=int(row.enabled),
            )
            for row in doc.lines
        ],
    }


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
        ).encode()
    ).hexdigest()


class RehabChargeScheme(Document):
    def validate(self):
        from rehab.charge_order_item import validate_selection

        parent = A.checked("Rehab Order Item", self.order_item)
        old = self.get_doc_before_save()
        if not old or old.docstatus != 1:
            validate_selection(parent.name)
        A.validate_link("Company", self.company, DOCTYPE, "company")
        frappe.db.get_value("Rehab Order Item", parent.name, "name", for_update=True)
        if old and old.docstatus == 1:
            self.therapy_type = old.therapy_type
        else:
            if not parent.get("legacy_therapy_type"):
                A.fail("独立医嘱项目请通过关联收费项目子表维护收费。")
            self.therapy_type = parent.legacy_therapy_type
        self.valid_from = day(self.valid_from, today())
        self.valid_upto = day(self.valid_upto) if self.valid_upto else None
        if self.valid_upto and self.valid_upto < self.valid_from:
            A.fail("方案截止日期不能早于生效日期。")
        if self.is_new():
            versions = frappe.db.sql(
                """select version from `tabRehab Charge Scheme`
                   where company=%s and order_item=%s order by version desc limit 1 for update""",
                (self.company, self.order_item),
            )
            latest = versions[0][0] if versions else 0
            self.version = int(latest) + 1
            self.version_key = digest([self.company, self.order_item, self.version])
        elif (
            self.order_item != old.order_item
            or self.company != old.company
            or self.version != old.version
            or self.version_key != old.version_key
        ):
            A.fail("方案所属医嘱项目、机构和版本创建后保持不变。")
        if old and old.docstatus == 1:
            if definition(self) != definition(old) or str(self.valid_from) != str(old.valid_from):
                A.fail("已发布方案内容不可修改，请创建新版本。")
            A.require(DOCTYPE, "submit", self)
            if self.valid_upto and self.valid_upto < today():
                A.fail("不能追溯结束已发布方案。")
        if not self.lines or len(self.lines) > 100:
            A.fail("收费关联方案须包含 1 至 100 条明细。")
        seen = set()
        for row in self.lines:
            if not row.line_key:
                row.line_key = secrets.token_hex(12)
            if row.line_key in seen:
                A.fail("关联明细标识重复。")
            seen.add(row.line_key)
            if row.quantity_mode not in ("Fixed", "Actual") or row.requirement not in (
                "Required",
                "Optional",
            ):
                A.fail("收费数量方式或必选属性无效。")
            row.default_qty = str(A.number(row.default_qty, True))
            row.enabled = A.switch(int(row.enabled))
            service = item(row.item_code)
            if row.enabled and service.disabled and (not old or old.docstatus != 1):
                A.fail("启用的关联明细不能使用已停用收费项目。")
            if not row.uom:
                row.uom = service.stock_uom
            if row.uom != service.stock_uom:
                A.fail("关联计价须使用收费项目的基本计价单位，以保证执行数量和医保数量一致。")
            pair = (row.item_code, row.uom)
            if pair in seen:
                A.fail("同一收费项目和单位不能重复关联。")
            seen.add(pair)
        self.content_digest = digest(definition(self))

    def before_submit(self):
        A.require(DOCTYPE, "submit", self)
        if not self.enabled or not any(row.enabled for row in self.lines):
            A.fail("发布方案须启用并包含有效收费明细。")
        self.check_period()
        for row in self.lines:
            if row.enabled:
                mark_managed(row.item_code)
        A.audit(self, "发布医嘱收费关联方案", self.change_reason or "")

    def before_update_after_submit(self):
        self.validate()
        if self.enabled:
            self.check_period()

    def check_period(self):
        candidates = frappe.db.sql(
            """select name,valid_from,valid_upto from `tabRehab Charge Scheme`
               where company=%s and order_item=%s and docstatus=1 and enabled=1 for update""",
            (self.company, self.order_item),
            as_dict=True,
        )
        if any(
            row.name != self.name
            and str(row.valid_from) <= str(self.valid_upto or "9999-12-31")
            and str(row.valid_upto or "9999-12-31") >= str(self.valid_from)
            for row in candidates
        ):
            A.fail("同一机构和医嘱项目存在重叠的已发布方案，请先调整原方案有效期。")

    def before_cancel(self):
        A.fail("收费关联方案保留历史，请使用停用或调整有效期操作。")

    def on_trash(self):
        if self.docstatus or A.linked(self):
            A.fail("已发布或已引用方案须保留历史。")


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_schemes(order_item=None, item_code=None, current=1, page_size=20):
    A.require(DOCTYPE, "read")
    filters = {}
    if order_item:
        A.checked("Rehab Order Item", order_item)
        filters["order_item"] = order_item
    if item_code:
        item(item_code)
        filters = [[key, "=", value] for key, value in filters.items()] + [
            ["Rehab Charge Scheme Item", "item_code", "=", item_code]
        ]
    names = A.query(
        DOCTYPE,
        fields=["name"],
        filters=filters,
        order_by="modified desc,name",
        limit=None,
        distinct=True,
    )
    # Never return a relation whose order catalogue target itself is hidden.
    visible_projects = (
        {row.name for row in A.query("Rehab Order Item", fields=["name"], limit=None)}
        if A.can("Rehab Order Item", "read")
        else set()
    )
    names = [
        row.name
        for row in names
        if frappe.db.get_value(DOCTYPE, row.name, "order_item") in visible_projects
    ]
    start = (A.integer(current, 1, 1000000) - 1) * A.integer(page_size)
    readable = A.fields(
        DOCTYPE,
        [
            "order_item",
            "company",
            "therapy_type",
            "version",
            "valid_from",
            "valid_upto",
            "enabled",
            "change_reason",
        ],
    )
    rows = []
    for name in names[start : start + A.integer(page_size)]:
        doc = A.checked(DOCTYPE, name)
        rows.append(
            {field: doc.get(field) for field in ["name", "modified", "docstatus", *readable]}
            | {
                "can_edit": can_edit(doc),
                "can_publish": not doc.docstatus and A.can(DOCTYPE, "submit", doc),
            }
        )
    return A.no_store(
        {"data": rows, "total": len(names), "success": True, "can_create": A.can(DOCTYPE, "create")}
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_scheme(name):
    doc = A.checked(DOCTYPE, name)
    A.checked("Rehab Order Item", doc.order_item)
    if not {"order_item", "company", "lines"}.issubset(
        A.fields(DOCTYPE, ["order_item", "company", "lines"])
    ):
        A.fail("缺少关联方案字段权限。", frappe.PermissionError)
    line_fields = LINE_FIELDS
    if not set(line_fields).issubset(
        A.fields("Rehab Charge Scheme Item", line_fields, parent=DOCTYPE)
    ):
        A.fail("缺少关联明细字段权限。", frappe.PermissionError)
    lines = []
    for row in doc.lines:
        item(row.item_code)
        lines.append({field: row.get(field) for field in ["name", "line_key", *line_fields]})
    readable = A.fields(
        DOCTYPE,
        [
            "order_item",
            "company",
            "therapy_type",
            "version",
            "valid_from",
            "valid_upto",
            "enabled",
            "change_reason",
        ],
    )
    return A.no_store(
        {
            "scheme": {
                field: doc.get(field) for field in ["name", "modified", "docstatus", *readable]
            }
            | {"lines": lines},
            "can_edit": can_edit(doc),
            "can_publish": not doc.docstatus and A.can(DOCTYPE, "submit", doc),
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def search_scheme_options(field, keyword=""):
    if not (A.can(DOCTYPE, "read") or A.can(DOCTYPE, "create")):
        A.fail("没有关联方案权限。", frappe.PermissionError)
    if field == "order_item":
        A.require("Rehab Order Item", "read")
        rows = A.query(
            "Rehab Order Item",
            fields=["name"],
            filters={"disabled": 0},
            or_filters={"name": ["like", A.like(keyword)]},
            order_by="name",
            limit=30,
        )
        return A.no_store([{"value": row.name, "label": row.name} for row in rows])
    if field == "company":
        return A.no_store(A.link_options("Company", keyword, DOCTYPE, "company"))
    if field == "item_code":
        A.require("Item", "read")
        fields = A.fields("Item", ["stock_uom"])
        rows = A.query(
            "Item",
            fields=["name", *fields],
            filters={"is_stock_item": 0, "is_sales_item": 1, "is_fixed_asset": 0, "disabled": 0},
            or_filters={"name": ["like", A.like(keyword)]},
            limit=30,
            order_by="name",
        )
        return A.no_store(
            [{"value": row.name, "label": row.name, "uom": row.get("stock_uom")} for row in rows]
        )
    A.fail("关联方案选项类型无效。")


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_scheme(data):
    data = A.payload(data, {"name", "modified", "values"})
    if data.get("name"):
        doc = A.checked(DOCTYPE, data["name"], "write", True)
        A.version(doc, data.get("modified"))
    else:
        A.require(DOCTYPE, "create")
        doc = frappe.new_doc(DOCTYPE)
    allowed = (
        {"valid_upto", "enabled", "change_reason"}
        if doc.docstatus
        else {
            "order_item",
            "company",
            "valid_from",
            "valid_upto",
            "enabled",
            "change_reason",
            "lines",
        }
    )
    values = A.payload(data.get("values"), allowed & set(A.fields(DOCTYPE, list(allowed), "write")))
    if "lines" in values:
        if not isinstance(values["lines"], list):
            A.fail("收费关联明细格式无效。")
        writable = A.fields("Rehab Charge Scheme Item", LINE_FIELDS, "write", parent=DOCTYPE)
        values["lines"] = [A.payload(row, writable) for row in values["lines"]]
    if "change_reason" in values:
        values["change_reason"] = A.text(values["change_reason"], 2000)
    else:
        A.fail("请填写配置或变更说明。")
    if "enabled" in values:
        values["enabled"] = A.switch(values["enabled"])
    doc.update(values)
    doc.save()
    A.audit(doc, "维护医嘱收费关联方案", doc.change_reason)
    return A.no_store({"name": doc.name, "modified": str(doc.modified)})


@frappe.whitelist(allow_guest=True, methods=["POST"])
def publish_scheme(data):
    data = A.payload(data, {"name", "modified", "confirm_name"})
    doc = A.checked(DOCTYPE, data.get("name"), "submit", True)
    A.require(DOCTYPE, "write", doc)
    A.version(doc, data.get("modified"))
    if data.get("confirm_name") != doc.name:
        A.fail("请输入完整方案编号以确认发布。")
    doc.submit()
    return A.no_store({"name": doc.name})
