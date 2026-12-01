"""Order catalogue dictionaries; native permissions remain authoritative."""

import frappe
from frappe.model.document import Document

from rehab import charge_access as A

TYPE = "Rehab Order Type"
CATEGORY = "Rehab Order Category"
ITEM = "Rehab Order Item"
FIELDS = {
    TYPE: ("code", "type_name", "business_kind", "sort_order", "disabled"),
    CATEGORY: ("code", "category_name", "order_type", "sort_order", "disabled"),
}


def dictionary(kind):
    if kind not in ("type", "category"):
        A.fail("未知医嘱字典。")
    return TYPE if kind == "type" else CATEGORY


def present_item_labels(rows, readable):
    for field, dt, label in (
        ("order_type", TYPE, "type_name"),
        ("order_category", CATEGORY, "category_name"),
    ):
        names = {r.get(field) for r in rows if r.get(field)}
        if (
            field not in readable
            or not names
            or not A.can(dt, "read")
            or label not in A.fields(dt, [label])
        ):
            continue
        labels = {
            r.name: r.get(label)
            for r in A.query(
                dt, fields=["name", label], filters={"name": ["in", list(names)]}, limit=len(names)
            )
        }
        for row in rows:
            if row.get(field) in labels:
                row[field + "_label"] = labels[row[field]]


def referenced(doctype, name):
    # Internal integrity checks, never used to disclose records or grant access.
    field = "order_type" if doctype == TYPE else "order_category"
    return bool(
        frappe.db.get_value(ITEM, {field: name}, "name", for_update=True)
        or (
            doctype == TYPE
            and frappe.db.get_value(CATEGORY, {"order_type": name}, "name", for_update=True)
        )
    )


class OrderDictionary(Document):
    def validate(self):
        self.code = A.text(self.code, 40)
        label = "type_name" if self.doctype == TYPE else "category_name"
        self.set(label, A.text(self.get(label)))
        self.sort_order = A.integer(self.sort_order or 0, 0, 1000000)
        self.disabled = A.switch(self.disabled or 0)
        old = self.get_doc_before_save()
        if old and self.code != old.code:
            A.fail("字典编码创建后不能修改。")
        if self.doctype == TYPE:
            if self.business_kind not in ("Treatment", "Assessment"):
                A.fail("请选择治疗或评估业务性质。")
            changed = old and self.business_kind != old.business_kind
        else:
            changed = not old or self.order_type != old.order_type
            if changed:
                parent = A.checked(TYPE, self.order_type, lock=True)
                if parent.disabled:
                    A.fail("不能选择已停用的医嘱类型。")
        if old and changed and referenced(self.doctype, self.name):
            A.fail("字典已被引用，不能更改业务性质或所属类型；请新建字典项。")

    def on_trash(self):
        if referenced(self.doctype, self.name) or A.linked(self):
            A.fail("字典已被引用，不能删除，请使用停用。")


def validate_item(doc, old):
    pair = (doc.get("order_type") or "", doc.get("order_category") or "")
    prior = (old.get("order_type") or "", old.get("order_category") or "") if old else None
    if pair == ("", "") and (
        prior == pair or (not old and frappe.flags.get("rehab_charge_catalog_migration"))
    ):
        return  # Grandfather existing unclassified records, never infer a type.
    if not all(pair):
        A.fail("请同时选择医嘱类型和医嘱分类。")
    if pair != prior:
        type_doc = A.checked(TYPE, pair[0], lock=True)
        category = A.checked(CATEGORY, pair[1], lock=True)
        if type_doc.disabled or category.disabled:
            A.fail("不能选择已停用的医嘱类型或分类。")
    else:
        category = frappe.get_doc(CATEGORY, pair[1])
    if category.order_type != pair[0]:
        A.fail("医嘱分类不属于所选医嘱类型，请重新选择。")


def assert_treatment(project):
    """Only call for new/unsigned treatment orders, never historical execution."""
    if not project or not project.get("order_type"):
        return
    type_doc = frappe.get_doc(TYPE, project.order_type, for_update=True)
    category = frappe.get_doc(CATEGORY, project.order_category, for_update=True)
    if type_doc.business_kind != "Treatment":
        A.fail("评估类医嘱项目不能用于治疗开立，请通过评估医嘱选择评估模板。")
    if type_doc.disabled or category.disabled or category.order_type != type_doc.name:
        A.fail("医嘱类型或分类已停用或变化，请重新核实项目。")


def treatment_filters():
    """A permission-query criterion; retain historical unclassified projects."""
    item = frappe.qb.DocType(ITEM)
    types = frappe.qb.DocType(TYPE)
    categories = frappe.qb.DocType(CATEGORY)
    valid_types = (
        frappe.qb.from_(types)
        .select(types.name)
        .where((types.business_kind == "Treatment") & (types.disabled == 0))
    )
    valid_categories = (
        frappe.qb.from_(categories)
        .select(categories.name)
        .where((categories.disabled == 0) & (categories.order_type == item.order_type))
    )
    legacy = (item.order_type.isnull() | (item.order_type == "")) & (
        item.order_category.isnull() | (item.order_category == "")
    )
    return (item.disabled == 0) & (
        legacy | (item.order_type.isin(valid_types) & item.order_category.isin(valid_categories))
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_options():
    A.staff()
    return A.no_store(
        {
            kind: {
                "can_read": A.can(dt, "read"),
                "can_create": A.can(dt, "create"),
                "read_fields": A.fields(dt, FIELDS[dt]),
                "write_fields": A.fields(dt, FIELDS[dt], "write"),
            }
            for kind, dt in (("type", TYPE), ("category", CATEGORY))
        }
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_entries(kind, current=1, page_size=20, keyword="", disabled=None, order_type=""):
    dt = dictionary(kind)
    A.require(dt, "read")
    fields = A.fields(dt, FIELDS[dt])
    filters = {}
    if disabled not in (None, ""):
        if "disabled" not in fields:
            A.fail("缺少状态字段权限。", frappe.PermissionError)
        filters["disabled"] = A.integer(disabled, 0, 1)
    if order_type:
        if dt != CATEGORY or "order_type" not in fields:
            A.fail("无权按类型筛选。", frappe.PermissionError)
        filters["order_type"] = A.text(order_type)
    criteria = {"filters": filters}
    if keyword:
        criteria["or_filters"] = {
            f: ["like", A.like(keyword)]
            for f in fields
            if f in ("code", "type_name", "category_name")
        }
    rows = A.query(
        dt,
        fields=["name", "modified", *fields],
        order_by="sort_order,name",
        offset=(A.integer(current, 1, 1000000) - 1) * A.integer(page_size),
        limit=A.integer(page_size),
        **criteria,
    )
    for row in rows:
        doc = frappe.get_lazy_doc(dt, row.name)
        row.update(can_edit=A.can(dt, "write", doc), can_delete=A.can(dt, "delete", doc))
    count = A.query(
        dt, fields=[{"COUNT": "name", "as": "total"}], order_by=None, limit=1, **criteria
    )
    return A.no_store(
        dict(
            data=rows,
            total=int(count[0].total) if count else 0,
            success=True,
            read_fields=fields,
            write_fields=A.fields(dt, FIELDS[dt], "write"),
            can_create=A.can(dt, "create"),
        )
    )


@frappe.whitelist(allow_guest=True, methods=["GET"])
def link_options(kind, keyword="", order_type="", current="", include_disabled=0):
    dt = dictionary(kind)
    A.require(dt, "read")
    fields = A.fields(dt, FIELDS[dt])
    label = "type_name" if dt == TYPE else "category_name"
    if not {label, "disabled"}.issubset(fields):
        A.fail("缺少字典名称或状态字段权限。", frappe.PermissionError)
    # GET query parameters arrive as strings; keep the same strict 0/1 check.
    if include_disabled in ("0", "1"):
        include_disabled = int(include_disabled)
    include_disabled = A.switch(include_disabled)
    filters = {} if include_disabled else {"disabled": 0}
    if dt == CATEGORY:
        if not order_type:
            return A.no_store([])
        if "order_type" not in fields:
            A.fail("缺少所属类型字段权限。", frappe.PermissionError)
        filters["order_type"] = A.text(order_type)
    rows = A.query(
        dt,
        fields=["name", label, "disabled"],
        filters=filters,
        or_filters={"name": ["like", A.like(keyword)], label: ["like", A.like(keyword)]},
        order_by="sort_order,name",
        limit=50,
    )
    if current and current not in {r.name for r in rows}:
        extra_filters = {"name": A.text(current)}
        if dt == CATEGORY:
            extra_filters["order_type"] = A.text(order_type)
        extra = A.query(dt, fields=["name", label, "disabled"], filters=extra_filters, limit=1)
        rows.extend(extra)
    return A.no_store(
        [
            dict(
                value=r.name,
                label=f"{r.get(label)} · {r.name}" + ("（停用）" if r.disabled else ""),
                disabled=bool(r.disabled and not include_disabled),
            )
            for r in rows
        ]
    )


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save_entry(data):
    data = A.payload(data, {"kind", "name", "modified", "values"})
    dt = dictionary(data.get("kind"))
    if data.get("name"):
        doc = A.checked(dt, data["name"], "write", lock=True)
        A.version(doc, data.get("modified"))
    else:
        A.require(dt, "create")
        doc = frappe.new_doc(dt)
    doc.update(A.payload(data.get("values"), A.fields(dt, FIELDS[dt], "write")))
    doc.save()
    A.audit(doc, "维护医嘱类型与分类")
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def delete_entry(data):
    data = A.payload(data, {"kind", "name", "modified"})
    doc = A.checked(dictionary(data.get("kind")), data.get("name"), "delete", lock=True)
    A.version(doc, data.get("modified"))
    frappe.delete_doc(doc.doctype, doc.name)
    return A.no_store(dict(deleted=True))
