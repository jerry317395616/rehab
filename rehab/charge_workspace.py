"""Read models for the service catalogue. Never infer medical permissions from an Item grant."""

from collections import Counter, defaultdict
from html import unescape
import frappe
from frappe.utils import today
from rehab import charge_access as A, charge_catalog_api as catalog, charge_price_api as P
from rehab import order_item_charges as C

ORDER = "Rehab Order Item"
THERAPY = "Therapy Type"
SCHEME = "Rehab Charge Scheme"
PERIODS = {
    "missing": "未定价",
    "active": "正常生效",
    "expiring": "即将到期",
    "conflict": "有效期冲突",
    "future": "尚未生效",
    "expired": "已过期",
    "unit": "计价单位不符",
    "gap": "有效期断档",
}


def readable(dt, fields):
    return A.can(dt, "read") and set(fields) <= set(A.fields(dt, fields))


def links(codes, on):
    """Resolve direct charges and time-limited published schemes independently."""
    orders = defaultdict(list)
    therapies = defaultdict(list)
    if (
        not codes
        or not readable(ORDER, ["disabled", "charge_items", "use_direct_charges"])
        or not set(C.FIELDS) <= set(A.fields(C.CHILD, C.FIELDS, parent=ORDER))
    ):
        return None, None
    rows = frappe.get_all(
        C.CHILD,
        filters=dict(parenttype=ORDER, parentfield="charge_items", item_code=["in", codes]),
        fields=["parent", *C.FIELDS],
    )
    plans = {}
    sf = ["order_item", "therapy_type", "lines", "enabled", "valid_from", "valid_upto"]
    child = "Rehab Charge Scheme Item"
    if readable(SCHEME, sf) and set(C.FIELDS) <= set(A.fields(child, C.FIELDS, parent=SCHEME)):
        lines = frappe.get_all(
            child,
            filters=dict(parenttype=SCHEME, parentfield="lines", item_code=["in", codes]),
            fields=["parent", *C.FIELDS],
        )
        if lines:
            plans = {
                p.name: p
                for p in A.query(
                    SCHEME,
                    filters={"name": ["in", list({l.parent for l in lines})], "docstatus": 1},
                    fields=["name", *sf[:2], *sf[3:]],
                    limit=None,
                )
            }
            for line in lines:
                if line.parent in plans:
                    line.scheme = line.parent
                    line.parent = plans[line.scheme].order_item
                    rows.append(line)
    owners = list({r.parent for r in rows})
    fields = A.fields(ORDER, ["item_name", "disabled", "use_direct_charges"])
    visible = (
        {
            r.name: r
            for r in A.query(
                ORDER, filters={"name": ["in", owners]}, fields=["name", *fields], limit=None
            )
        }
        if owners
        else {}
    )
    for row in rows:
        p = visible.get(row.parent)
        if not p or bool(p.use_direct_charges) == bool(row.get("scheme")):
            continue
        plan = plans.get(row.get("scheme"))
        active = bool(
            row.enabled
            and not p.disabled
            and (
                not plan
                or (
                    plan.enabled
                    and (not plan.valid_from or str(plan.valid_from) <= on)
                    and (not plan.valid_upto or str(plan.valid_upto) >= on)
                )
            )
        )
        orders[row.item_code].append(
            dict(
                name=p.name,
                label=p.get("item_name"),
                active=active,
                scheme=row.get("scheme"),
                **{k: row.get(k) for k in C.FIELDS if k != "item_code"},
            )
        )
    tc = "Rehab Therapy Order Item"
    if not readable(
        THERAPY, ["rehab_order_items", "disabled", "rehab_catalog_disabled"]
    ) or not A.fields(tc, ["order_item"], parent=THERAPY):
        return orders, None
    source = defaultdict(set)
    if visible:
        for row in frappe.get_all(
            tc,
            filters=dict(
                parenttype=THERAPY,
                parentfield="rehab_order_items",
                order_item=["in", list(visible)],
            ),
            fields=["parent", "order_item"],
        ):
            source[row.order_item].add(row.parent)
    ts = {n for group in source.values() for n in group} | {
        r.therapy_type for r in plans.values() if r.therapy_type
    }
    tf = A.fields(
        THERAPY,
        ["rehab_display_label", "rehab_treatment_code", "disabled", "rehab_catalog_disabled"],
    )
    projects = (
        {
            r.name: r
            for r in A.query(
                THERAPY, filters={"name": ["in", list(ts)]}, fields=["name", *tf], limit=None
            )
        }
        if ts
        else {}
    )
    for code, lines in orders.items():
        for line in lines:
            names = [plans[line["scheme"]].therapy_type] if line["scheme"] else source[line["name"]]
            for name in sorted(names):
                if t := projects.get(name):
                    therapies[code].append(
                        dict(
                            name=t.name,
                            label=t.get("rehab_display_label") or t.name,
                            code=t.get("rehab_treatment_code"),
                            order=line["name"],
                            active=bool(
                                line["active"] and not t.disabled and not t.rehab_catalog_disabled
                            ),
                        )
                    )
    return orders, therapies


def decorate(rows, price_list, on, detail=False, include_links=True):
    codes = [r.name for r in rows]
    prices = P.current_prices(rows, price_list, on, diagnostics=True) if price_list else {}
    # Without an explicit book we can flag items with no standard rate records,
    # but cannot select a billable price or infer a zero amount.
    no_record = set()
    if (
        codes
        and not price_list
        and readable(
            "Item Price",
            [
                "item_code",
                "uom",
                "price_list_rate",
                "price_list",
                "currency",
                "valid_from",
                "valid_upto",
            ],
        )
    ):
        records = A.query(
            "Item Price",
            fields=["item_code", "uom"],
            filters=P.base_conditions(["in", codes]),
            limit=None,
        )
        existing = {(p.item_code, p.uom) for p in records}
        no_record = {
            r.name for r in rows if r.get("stock_uom") and (r.name, r.stock_uom) not in existing
        }
    orders, therapies = links(codes, on) if include_links else (None, None)
    for r in rows:
        issues = []
        tips = []
        if r.name in no_record:
            r.no_record = True
            issues.append("未见基本单位价格记录")
        if price_list:
            price = r.price = prices[r.name]
            if price["status"] != "priced":
                issues.append(PERIODS[price["period"]])
            elif price["period"] == "expiring":
                tips.append("价格将在 30 天内到期")
        if orders is not None:
            active = [x for x in orders[r.name] if x["active"]]
            r.order_count = len({x["name"] for x in active})
            if not active:
                tips.append("未见有效医嘱关联")
            elif r.get("stock_uom") and any(x["uom"] != r.stock_uom for x in active):
                issues.append("医嘱计价单位不符")
            if any(float(x["default_qty"] or 0) <= 0 for x in active):
                issues.append("收费数量待核对")
            if detail:
                r.orders = orders[r.name]
        if therapies is not None:
            r.therapy_count = len({x["name"] for x in therapies[r.name] if x["active"]})
            if r.get("order_count") and not r.therapy_count:
                tips.append("未见启用的关联治疗项目")
            if detail:
                r.therapies = therapies[r.name]
        if r.get("disabled"):
            tips.append("停用中")
        r.issues = issues
        r.tips = tips


def select_rows(
    keyword="",
    item_group="",
    disabled=None,
    price_list=None,
    on_date=None,
    sort_field="modified",
    sort_order="descend",
    focus="all",
    export=False,
):
    fields, cond = catalog._filter_items(keyword, item_group, disabled, sort_field, sort_order)
    if not export:
        fields = [k for k in fields if k != "description"]
    if export:
        A.require("Item", "export")
        if price_list or focus in ("unpriced", "review"):
            A.require("Item Price", "export")
    rows = A.query(
        "Item",
        fields=fields,
        order_by=f"{sort_field} {'asc' if sort_order == 'ascend' else 'desc'},name asc",
        limit=None,
        **cond,
    )
    on = P.day(on_date, today())
    decorate(
        rows,
        price_list,
        on,
        include_links=not export or (A.can(ORDER, "export") and A.can(THERAPY, "export")),
    )

    def keys(r):
        result = {"all"}
        if r.get("disabled") == 0:
            result.add("enabled")
        if r.get("order_count") == 0:
            result.add("unlinked")
        if r.issues or any(t != "停用中" for t in r.tips):
            result.add("review")
        if r.get("no_record"):
            result.add("unpriced")
        if r.get("price"):
            result.add(r.price["period"])
            if r.price["status"] != "priced":
                result.add("unpriced")
        return result

    totals = Counter(k for row in rows for k in keys(row))
    return [r for r in rows if focus in keys(r)], dict(totals)


def listing(current, page_size, *args):
    records, totals = select_rows(*args)
    size = A.integer(page_size)
    offset = (A.integer(current, 1, 1000000) - 1) * size
    page = records[offset : offset + size]
    for r in page:
        doc = frappe.get_lazy_doc("Item", r.name)
        r.update(can_edit=A.can("Item", "write", doc), can_delete=A.can("Item", "delete", doc))
    return A.no_store(dict(data=page, total=len(records), totals=totals, success=True))


@frappe.whitelist(methods=["GET"])
def overview(item_code, price_list="", on_date=""):
    row = frappe._dict(catalog.get_item(item_code)["item"])
    decorate([row], price_list, P.day(on_date, today()), True)
    return A.no_store(row)


@frappe.whitelist(methods=["GET"])
def history(item_code):
    doc = catalog.item(item_code)
    refs = [("Item", [doc.name])]
    if readable("Item Price", ["item_code", "note"]):
        prices = A.query(
            "Item Price", fields=["name"], filters=P.base_conditions(item_code), limit=None
        )
        if prices:
            refs.append(("Item Price", [r.name for r in prices]))
    events = [dict(action="创建项目", creation=doc.creation, owner=doc.owner, source=doc.name)]
    for dt, names in refs:
        logs = frappe.get_all(
            "Comment",
            filters=dict(
                reference_doctype=dt,
                reference_name=["in", names],
                comment_type="Edit",
                creation=[">=", doc.creation],
            ),
            fields=["creation", "owner", "content", "reference_name"],
            order_by="creation desc",
            limit_page_length=100,
        )
        for event in logs:
            action, _, detail = unescape(event.content or "").partition("：")
            if action in (
                "停用收费项目",
                "启用收费项目",
                "维护康复收费项目",
                "新增收费价格",
                "维护尚未生效的收费价格",
                "调价并保留原价格",
                "新增调价记录",
                "维护价格依据",
            ):
                events.append(
                    dict(
                        action=action,
                        source=event.reference_name,
                        creation=event.creation,
                        owner=event.owner,
                        detail=detail if dt == "Item Price" else "",
                    )
                )
    return A.no_store(sorted(events, key=lambda x: str(x["creation"]), reverse=True)[:100])


def dependencies(code, lock=False):
    """Inspect frozen lines, including the older published-scheme representation."""
    suffix = " FOR UPDATE" if lock else ""
    affected = frappe.db.sql(
        """SELECT o.name,o.status,o.sessions_planned,o.rehab_charge_snapshot
        FROM `tabRehab Order` o WHERE o.docstatus!=2 AND o.status NOT IN ('Cancelled','Rejected')
        AND (EXISTS (SELECT 1 FROM `tabRehab Order Item Charge` c
          WHERE c.parenttype='Rehab Order' AND c.parent=o.name AND c.enabled=1 AND c.item_code=%s)
          OR o.rehab_charge_scheme IN (SELECT parent FROM `tabRehab Charge Scheme Item`
          WHERE parenttype='Rehab Charge Scheme' AND item_code=%s)) ORDER BY o.name"""
        + suffix,
        (code, code),
        as_dict=True,
    )
    orders = {}
    import json

    for row in affected:
        plan = json.loads(row.rehab_charge_snapshot or "{}").get("definition", {})
        if not plan or any(
            x.get("item_code") == code and x.get("enabled") for x in plan.get("lines", [])
        ):
            orders[row.name] = row
    pending = set()
    completed = Counter()
    if orders:
        sessions = frappe.db.sql(
            """SELECT name,rehab_order FROM `tabTherapy Session`
              WHERE docstatus=1 AND rehab_order IN %s ORDER BY name"""
            + suffix,
            (tuple(orders),),
            as_dict=True,
        )
        for r in sessions:
            completed[r.rehab_order] += 1
            pending.add(r.name)
        if pending:
            charged = frappe.db.sql(
                """SELECT i.reference_dn FROM `tabSales Invoice Item` i
               JOIN `tabSales Invoice` v ON i.parent=v.name
               WHERE i.reference_dt='Therapy Session' AND i.reference_dn IN %s AND v.docstatus!=2
               AND i.docstatus!=2 AND COALESCE(v.is_return,0)=0"""
                + suffix,
                (tuple(sorted(pending)),),
            )
            pending.difference_update(x[0] for x in charged)
    invoices = frappe.db.sql(
        """SELECT v.name,v.docstatus FROM `tabSales Invoice` v
        JOIN `tabSales Invoice Item` i ON i.parent=v.name
        WHERE v.docstatus!=2 AND i.item_code=%s AND i.reference_dt='Therapy Session'
        AND COALESCE(v.is_return,0)=0 ORDER BY v.name"""
        + suffix,
        (code,),
        as_dict=True,
    )
    return {
        "orders": {n for n, r in orders.items() if completed[n] < int(r.sessions_planned or 1)},
        "pending": pending,
        "drafts": {r.name for r in invoices if not r.docstatus},
        "history": {r.name for r in invoices if r.docstatus},
    }


def assert_can_disable(code):
    counts = dependencies(code, True)
    if counts["pending"] or counts["drafts"]:
        A.fail("存在待收费治疗记录或收费草稿，请先核对处理后再停用。")


@frappe.whitelist(methods=["GET"])
def impact(item_code):
    doc = catalog.item(item_code, "write")
    result = dependencies(doc.name)
    types = {
        "orders": "Rehab Order",
        "pending": "Therapy Session",
        "drafts": "Sales Invoice",
        "history": "Sales Invoice",
    }
    visible = {}
    for k, names in result.items():
        dt = types[k]
        if A.can(dt, "read"):
            visible[k] = (
                len(A.query(dt, fields=["name"], filters={"name": ["in", list(names)]}, limit=None))
                if names
                else 0
            )
    return A.no_store(dict(counts=visible, blocked=bool(result["pending"] or result["drafts"])))
