"""Permission-scoped facets and configuration checks for the order directory."""

from collections import Counter, defaultdict

import frappe

from rehab import charge_access as A
from rehab import order_item_charges as C
from rehab.order_classification import CATEGORY, ITEM, TYPE

THERAPY = "Therapy Type"
THERAPY_LINK = "Rehab Therapy Order Item"
UNSET = "__unset__"
CLASSIFICATION = ("order_type", "order_category")


def _note(row, message, *, unknown=False):
    notes = row["unchecked" if unknown else "issues"]
    if message not in notes:
        notes.append(message)


def _dictionary(dt, label, extra, names=None):
    if names == [] or not A.can(dt, "read"):
        return {}
    fields = A.fields(dt, [label, "disabled", "sort_order", extra])
    rows = A.query(
        dt,
        fields=["name", *fields],
        filters={"name": ["in", names]} if names is not None else {},
        order_by="sort_order,name" if "sort_order" in fields else "name",
        limit=None,
    )
    return {row.name: row for row in rows}


def _classify(rows, readable, *, include_tree):
    def options(field, dt, label, extra):
        if field not in readable:
            return {}
        ids = None if include_tree else sorted({r[field] for r in rows if r.get(field)})
        return _dictionary(dt, label, extra, ids)

    types = options("order_type", TYPE, "type_name", "business_kind")
    categories = options("order_category", CATEGORY, "category_name", "order_type")
    for row in rows:
        for field, title, entries, label in (
            ("order_type", "医嘱类型", types, "type_name"),
            ("order_category", "医嘱分类", categories, "category_name"),
        ):
            if field not in readable:
                _note(row, f"{title}字段不可见", unknown=True)
                continue
            if not row.get(field):
                _note(row, f"未设置{title}")
                continue
            entry = entries.get(row[field])
            # A missing row in a permission-scoped dictionary does not prove deletion.
            if not entry:
                _note(row, f"{title}不可见或已变更", unknown=True)
                continue
            if entry.get(label):
                row[field + "_label"] = entry[label]
            if entry.get("disabled") is None:
                _note(row, f"{title}状态不可见", unknown=True)
            elif entry["disabled"]:
                _note(row, f"{title}已停用")
            if field == "order_category" and row.get("order_type"):
                if not entry.get("order_type"):
                    _note(row, "分类归属无法核验", unknown=True)
                elif entry["order_type"] != row["order_type"]:
                    _note(row, "医嘱分类与类型不匹配")
    return types, categories


def _tree(rows, types, categories, readable):
    if "order_type" not in readable:
        return []
    counts = Counter()
    for row in rows:
        parent = row.get("order_type") or UNSET
        counts[parent] += 1
        counts[parent, row.get("order_category") or UNSET] += 1

    def node(entry, label, count):
        result = dict(value=entry.name, label=entry.get(label) or entry.name, count=count)
        if entry.get("disabled") is not None:
            result["disabled"] = bool(entry["disabled"])
        return result

    by_type = defaultdict(list)
    for category in categories.values():
        parent = category.get("order_type")
        if parent in types:
            by_type[parent].append(node(category, "category_name", counts[parent, category.name]))
    result = []
    for name, entry in types.items():
        children = by_type[name]
        if "order_category" in readable and counts[name, UNSET]:
            children.append(dict(value=UNSET, label="未分类", count=counts[name, UNSET]))
        result.append(dict(**node(entry, "type_name", counts[name]), children=children))
    if counts[UNSET]:
        result.append(dict(value=UNSET, label="未设置类型", count=counts[UNSET], children=[]))
    return result


def _therapies(rows, types):
    # An enabled, in-scope treatment with execution billing turned on is
    # sufficient to require a charge. A hidden flag cannot establish that.
    billing = {}
    if not rows:
        return billing
    fields = A.fields(
        THERAPY,
        [
            "rehab_order_items",
            "rehab_display_label",
            "rehab_catalog_disabled",
            "disabled",
            "rehab_charge_on_execution",
        ],
    )
    if (
        not A.can(THERAPY, "read")
        or "rehab_order_items" not in fields
        or "order_item" not in A.fields(THERAPY_LINK, ["order_item"], parent=THERAPY)
    ):
        for row in rows:
            if types.get(row.get("order_type"), {}).get("business_kind") != "Assessment":
                _note(row, "无权核验治疗项目关联", unknown=True)
        return billing
    # Child tables inherit their parent's permissions. Resolve parent identities
    # internally and use only scoped Therapy Type results for display and counts.
    links = frappe.get_all(
        THERAPY_LINK,
        fields=["parent", "order_item"],
        filters={
            "parenttype": THERAPY,
            "parentfield": "rehab_order_items",
            "order_item": ["in", [row["name"] for row in rows]],
        },
        order_by="parent,idx",
    )
    parents = sorted({link.parent for link in links})
    visible = (
        {
            doc.name: doc
            for doc in A.query(
                THERAPY,
                fields=["name", *(f for f in fields if f != "rehab_order_items")],
                filters={"name": ["in", parents]},
                limit=None,
            )
        }
        if parents
        else {}
    )
    mapping = defaultdict(dict)
    for link in links:
        mapping[link.order_item][link.parent] = visible.get(link.parent)

    for row in rows:
        kind = types.get(row.get("order_type"), {}).get("business_kind")
        mapped = mapping[row["name"]]
        known = [doc for doc in mapped.values() if doc]
        if len(mapped) != len(known):
            _note(row, "治疗项目关联无法完整核验", unknown=True)
        else:
            row["therapy_count"] = len(known)
        if not mapped:
            if kind == "Treatment":
                _note(row, "未关联治疗项目")
            elif kind != "Assessment" and row.get("order_type"):
                _note(row, "无法核验医嘱业务性质", unknown=True)
        for doc in known:
            if doc.get("disabled") or doc.get("rehab_catalog_disabled"):
                _note(row, "关联治疗项目已停用")
            elif doc.get("disabled") is None or doc.get("rehab_catalog_disabled") is None:
                _note(row, "治疗项目状态不可见", unknown=True)
            elif kind != "Assessment":
                if doc.get("rehab_charge_on_execution") is None:
                    billing.setdefault(row["name"], None)
                elif doc["rehab_charge_on_execution"]:
                    billing[row["name"]] = True
        if known:
            row["therapy_first"] = known[0].get("rehab_display_label") or known[0].name
    return billing


def _unrestricted_prices():
    """Only infer absence when an Item Price read cannot be narrowed by user scope."""
    if frappe.session.user == "Administrator":
        return True
    from frappe.core.doctype.user_permission.user_permission import get_user_permissions
    from frappe.permissions import get_role_permissions

    hooks = frappe.get_hooks("permission_query_conditions", {})
    permissions = get_role_permissions(frappe.get_meta("Item Price"))
    return not (
        "read" in (permissions.get("if_owner") or {})
        or get_user_permissions()
        or hooks.get("Item Price")
        or hooks.get("*")
    )


def _check_prices(selected, price_list, on_date):
    from rehab.charge_price_api import current_prices

    if not A.can("Item Price", "read"):
        for row, _ in selected:
            _note(row, "无权核验所选价目表或价格", unknown=True)
        return
    items = {doc.name: doc for _, doc in selected}
    try:
        prices = current_prices(list(items.values()), A.text(price_list), on_date)
    except frappe.PermissionError:
        for row, _ in selected:
            _note(row, "无权核验所选价目表或价格", unknown=True)
        return
    complete = _unrestricted_prices()
    for row, doc in selected:
        status = prices.get(doc.name, {}).get("status")
        if status == "ambiguous":
            _note(row, "所选价目表存在重叠的有效价格")
        elif status == "missing" and complete:
            _note(row, "所选价目表缺少当日有效价格")
        elif status != "priced" or not complete:
            _note(row, "当前权限下无法核验唯一有效价格", unknown=True)


def _charges(rows, readable, billing, price_list, on_date):
    from rehab.charge_catalog_api import SERVICE

    direct = []
    for row in rows:
        if row.get("use_direct_charges") is None:
            _note(row, "收费关联方式不可见", unknown=True)
        elif not row["use_direct_charges"]:
            _note(row, "沿用历史收费方案，需按机构和日期核验", unknown=True)
        else:
            direct.append(row)
    if not direct:
        return
    fields = A.fields(C.CHILD, ["item_code", "enabled", "uom"], parent=ITEM)
    if (
        "charge_items" not in readable
        or not {"enabled", "item_code"}.issubset(fields)
        or not A.can("Item", "read")
    ):
        for row in direct:
            _note(row, "无权核验收费项目关联", unknown=True)
        return

    # Only read child rows of authorized order items; never project unrestricted masters.
    lines = frappe.get_all(
        C.CHILD,
        fields=["parent", *fields],
        filters={
            "parenttype": ITEM,
            "parentfield": "charge_items",
            "parent": ["in", [row["name"] for row in direct]],
        },
        order_by="parent,idx",
    )
    codes = sorted({line.item_code for line in lines if line.enabled and line.item_code})
    item_fields = A.fields("Item", ["item_name", "stock_uom", "disabled"])
    visible = (
        {
            doc.name: doc
            for doc in A.query(
                "Item",
                fields=["name", *item_fields],
                filters={**SERVICE, "name": ["in", codes]},
                limit=None,
            )
        }
        if codes
        else {}
    )
    mapping = defaultdict(list)
    for line in lines:
        mapping[line.parent].append(line)

    selected = []
    for row in direct:
        linked = mapping[row["name"]]
        active = [line for line in linked if line.enabled]
        if not active:
            required = billing.get(row["name"], False)
            if required:
                _note(row, "收费关联均已停用" if linked else "未关联收费项目")
            elif required is None:
                _note(row, "无法核验治疗项目是否开启执行计费", unknown=True)
        count = 0
        for line in active:
            doc = visible.get(line.item_code)
            if doc is None:
                _note(row, "收费项目不可见或已变更", unknown=True)
                continue
            count += 1
            if count == 1:
                row["charge_first"] = doc.get("item_name") or doc.name
            if doc.get("disabled"):
                _note(row, "关联收费项目已停用")
            elif doc.get("disabled") is None:
                _note(row, "收费项目状态不可见", unknown=True)
            elif "stock_uom" not in doc or "uom" not in line:
                _note(row, "收费项目计价单位不可见", unknown=True)
            elif not line.uom or line.uom != doc.stock_uom:
                _note(row, "收费关联与基本计价单位不一致")
            elif price_list:
                selected.append((row, doc))
        if count == len(active):
            row["charge_count"] = count

    if selected:
        _check_prices(selected, price_list, on_date)


def annotate(rows, readable, price_list, on_date, *, include_tree=False):
    for row in rows:
        row.update(issues=[], unchecked=[], charge_count=None, therapy_count=None)
        mode = row.get("use_direct_charges")
        row["use_direct_charges"] = bool(mode) if mode is not None else None
    types, categories = _classify(rows, readable, include_tree=include_tree)
    billing = _therapies(rows, types)
    _charges(rows, readable, billing, price_list, on_date)
    return types, categories


def directory(
    fields,
    current,
    page_size,
    keyword,
    disabled,
    order_type,
    order_category,
    needs_attention,
    price_list,
    on_date,
):
    A.require(ITEM, "read")
    page = A.integer(current, 1, 1000000)
    size = A.integer(page_size)
    allowed = A.fields(ITEM, [*fields, "use_direct_charges"])
    readable = [f for f in allowed if f not in ("charge_items", "use_direct_charges")]
    state = None
    if disabled not in (None, ""):
        if "disabled" not in readable:
            A.fail("无权按启停状态筛选。", frappe.PermissionError)
        state = A.integer(disabled, 0, 1)
    attention = A.integer(needs_attention, 0, 1)
    nodes = {}
    for field, value in zip(CLASSIFICATION, (order_type, order_category), strict=True):
        if value:
            if field not in readable:
                A.fail("无权按医嘱类型或分类筛选。", frappe.PermissionError)
            nodes[field] = A.text(value)
    criteria = {}
    if keyword:
        pattern = A.like(keyword)
        criteria["or_filters"] = {
            field: ["like", pattern]
            for field in ("name", "item_name")
            if field == "name" or field in readable
        }
    # Classify the full authorized search, not merely the displayed page. Keep
    # large descriptions out of this projection and fetch them only for the page.
    projection = [f for f in (*CLASSIFICATION, "disabled", "use_direct_charges") if f in allowed]
    rows = A.query(
        ITEM,
        fields=["name", *projection],
        order_by="modified desc,name",
        limit=None,
        **criteria,
    )
    types, categories = annotate(rows, allowed, price_list, on_date, include_tree=True)
    by_node = [r for r in rows if all((r.get(f) or UNSET) == value for f, value in nodes.items())]
    state_visible = "disabled" in readable
    summary = dict(
        total=len(by_node),
        enabled=sum(not r["disabled"] for r in by_node) if state_visible else None,
        disabled=sum(bool(r["disabled"]) for r in by_node) if state_visible else None,
        needs_attention=sum(bool(r["issues"]) for r in by_node),
        unknown=sum(not r["issues"] and bool(r["unchecked"]) for r in by_node),
    )

    def matches(row):
        return (state is None or row.get("disabled") == state) and (not attention or row["issues"])

    tree = _tree((r for r in rows if matches(r)), types, categories, readable)
    filtered = [r for r in by_node if matches(r)]
    selected = filtered[(page - 1) * size : page * size]
    data = []
    if selected:
        details = {
            r.name: r
            for r in A.query(
                ITEM,
                fields=["name", "modified", *readable],
                filters={"name": ["in", [row.name for row in selected]]},
                limit=None,
            )
        }
        can_write = A.can(ITEM, "write")
        for row in selected:
            detail = details.get(row.name)
            if not detail:
                continue
            detail.update(row)
            detail["can_edit"] = can_write and bool(
                frappe.has_permission(ITEM, "write", doc=frappe.get_lazy_doc(ITEM, row.name))
            )
            data.append(detail)
    return A.no_store(
        dict(
            data=data,
            total=len(filtered),
            success=True,
            tree=tree,
            summary=summary,
            read_fields=readable,
            can_create=A.can(ITEM, "create"),
        )
    )
