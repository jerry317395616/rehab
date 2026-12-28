"""Validate every mapped charge against a frozen order and real execution source."""

from collections import defaultdict
from decimal import Decimal

import frappe
from rehab import execution_charge_scope as collection

from rehab import charge_access as A
from rehab.charge_binding import mapped_lines, snapshot
from rehab.charge_scheme import digest


def line_for(order, row):
    lines = mapped_lines(order)
    if lines is None:
        if row.get("rehab_charge_scheme") or row.get("rehab_charge_line"):
            A.fail("历史单项医嘱不能补写多收费方案标识。")
        return None
    matches = [
        line
        for line in lines
        if line["item_code"] == row.get("item_code") and line["uom"] == row.get("uom")
    ]
    if len(matches) != 1:
        A.fail("收费项目或单位不在该医嘱确认的收费关联明细中。")
    line = matches[0]
    if row.get("rehab_charge_scheme") not in (None, "", order.rehab_charge_scheme) or row.get(
        "rehab_charge_line"
    ) not in (None, "", line["key"]):
        A.fail("收费行的方案版本或关联明细来源不一致。")
    row.rehab_charge_scheme = order.rehab_charge_scheme
    row.rehab_charge_line = line["key"]
    return line


def accepts(order_name, row):
    if not order_name:
        return False
    order = A.checked("Rehab Order", order_name)
    if not snapshot(order):
        return False
    line_for(order, row)
    return True


def extra_item_codes(codes, company=None):
    if not codes:
        return set()
    # Used solely as an enforcement predicate so stripping all clinical markers
    # cannot turn a mapped service into an unguarded ordinary invoice row.
    legacy = set(
        frappe.db.sql(
            """select distinct c.item_code from `tabRehab Charge Scheme Item` c
        join `tabRehab Charge Scheme` p on p.name=c.parent
        where p.docstatus=1 and c.item_code in %(codes)s
        and (%(company)s is null or p.company=%(company)s)""",
            {"codes": tuple(codes), "company": company},
            pluck=True,
        )
    )
    direct = frappe.db.sql(
        """select distinct c.item_code from `tabRehab Order Item Charge` c
        join `tabRehab Order Item` p on p.name=c.parent
        where c.parenttype='Rehab Order Item' and c.parentfield='charge_items'
        and p.use_direct_charges=1 and c.item_code in %(codes)s
        union
        select distinct c.item_code from `tabRehab Order Item Charge` c
        join `tabRehab Order` o on o.name=c.parent
        where c.parenttype='Rehab Order' and c.parentfield='rehab_charge_items'
        and c.item_code in %(codes)s
        and (%(company)s is null or o.company=%(company)s)""",
        {"codes": tuple(codes), "company": company},
        pluck=True,
    )
    return legacy | set(direct)


def validate_invoice(doc, method=None):
    groups = defaultdict(list)
    for row in doc.get("items") or []:
        if not row.get("rehab_order"):
            continue
        if not (
            frappe.db.get_value("Rehab Order", row.rehab_order, "rehab_charge_snapshot")
            or frappe.db.get_value("Rehab Order", row.rehab_order, "rehab_charge_scheme")
        ):
            if (
                row.get("rehab_charge_line")
                or row.get("rehab_charge_price")
                or row.get("rehab_charge_scheme")
            ):
                A.fail("历史收费明细不能补写新方案来源。")
            continue
        order = A.checked("Rehab Order", row.rehab_order)
        if row.get("reference_dt") != "Therapy Session" or not row.get("reference_dn"):
            A.fail("多收费医嘱须逐行关联实际治疗记录。")
        line = line_for(order, row)
        if not doc.get("is_return"):
            quantity = A.number(row.qty, True)
            if line["quantity_mode"] == "Fixed" and quantity != Decimal(line["default_qty"]):
                A.fail("收费数量与医嘱确认的固定数量不一致。")
        groups[(order.name, row.reference_dn)].append((row, line))
    for (order_name, session), rows in groups.items():
        order = frappe.get_doc("Rehab Order", order_name, for_update=True)
        frappe.db.get_value("Therapy Session", session, "name", for_update=True)
        keys = [line["key"] for _, line in rows]
        if len(keys) != len(set(keys)):
            A.fail("同一次治疗的同一收费关联明细不能重复收费。")
        if not doc.get("is_return"):
            if frappe.db.sql(
                """select i.name from `tabSales Invoice Item` i
                   join `tabSales Invoice` p on p.name=i.parent
                   where i.reference_dt='Therapy Session' and i.reference_dn=%s
                   and p.docstatus!=2 and coalesce(p.is_return,0)=0 and i.parent!=%s
                   limit 1 for update""",
                (session, doc.name or ""),
            ):
                A.fail("此治疗记录已有未撤销的收费或待提交收费。")
            required = {
                line["key"] for line in mapped_lines(order) if line["requirement"] == "Required"
            }
            if not required.issubset(keys):
                A.fail("本次收费缺少该医嘱方案中的必选收费明细。")
            verify_prices(doc, session, rows)
        else:
            original = A.checked("Sales Invoice", doc.return_against)
            for row, _ in rows:
                source = next(
                    (
                        entry
                        for entry in original.items
                        if entry.name == row.get("sales_invoice_item")
                    ),
                    None,
                )
                if (
                    not source
                    or source.get("rehab_charge_line") != row.rehab_charge_line
                    or (source.get("rehab_charge_scheme") or "") != (row.rehab_charge_scheme or "")
                ):
                    A.fail("退款须保留原收费明细的医嘱关联版本。")
                if row.get("rehab_charge_price") not in (
                    None,
                    "",
                    source.get("rehab_charge_price"),
                ):
                    A.fail("退款须使用原收费价格来源。")
                row.rehab_charge_price = source.get("rehab_charge_price")


def verify_prices(invoice, session, rows):
    from rehab.charge_catalog_api import item
    from rehab.charge_price_api import current_prices

    if not invoice.get("selling_price_list"):
        A.fail("请明确选择收费价目表。")
    items = []
    for row, _ in sorted(rows, key=lambda pair: pair[0].item_code):
        doc = item(row.item_code, lock=True)
        if doc.stock_uom != row.uom:
            A.fail("收费项目的基本计价单位已变化，请先核实医嘱冻结单位与目录配置。")
        if doc.disabled:
            A.fail("收费项目已停用，请核对本次收费。")
        items.append(frappe._dict(name=doc.name, stock_uom=doc.stock_uom))
    prices = current_prices(
        items,
        invoice.selling_price_list,
        frappe.db.get_value("Therapy Session", session, "start_date"),
        lock=True,
    )
    for row, _ in rows:
        price = prices[row.item_code]
        if price["status"] != "priced" or price["currency"] != invoice.currency:
            A.fail("实际服务日缺少唯一有效价格，或价格币种与收费单不一致。")
        if A.number(row.get("price_list_rate")) != A.number(price["amount"]):
            A.fail("收费明细的目录单价与实际服务日的有效价格不一致。")
        if row.get("rehab_charge_price") not in (None, "", price["name"]):
            A.fail("收费明细的价格来源已变化，请重新核价。")
        row.rehab_charge_price = price["name"]


@collection.collection_endpoint(allow_guest=True, methods=["POST"])
def preview_session(data):
    """Return provenance-complete draft rows; native invoice creation owns totals."""
    data = A.payload(data, {"session", "price_list", "selections", "execution_queue"})
    A.require("Sales Invoice", "create")
    session = A.checked("Therapy Session", data.get("session"))
    if session.docstatus != 1:
        A.fail("请选择已提交的实际治疗记录。")
    from rehab.eligibility import assert_authorized_order, billing_service_at

    order = assert_authorized_order(
        session.rehab_order,
        patient=session.patient,
        therapy_type=session.therapy_type,
        company=session.company,
        lock=True,
        service_at=billing_service_at(session),
    )
    if A.switch(data.get("execution_queue", 0)):
        from rehab.execution_charging import assert_reviewable

        assert_reviewable(session, order)
    lines = mapped_lines(order)
    if lines is None:
        A.fail("此医嘱使用历史单项收费方式。")
    selections = data.get("selections") or {}
    if not isinstance(selections, dict) or set(selections) - {line["key"] for line in lines}:
        A.fail("收费选择包含不属于该医嘱的明细。")
    from rehab.charge_catalog_api import item
    from rehab.charge_price_api import current_prices

    chosen = []
    for line in lines:
        selected = selections.get(line["key"])
        if line["key"] not in selections and line["requirement"] == "Optional":
            continue
        qty = A.number(selected if selected is not None else line["default_qty"], True)
        if line["quantity_mode"] == "Actual" and selected is None:
            A.fail("按实际数量收费的明细须明确填写本次数量。")
        if line["quantity_mode"] == "Fixed" and qty != Decimal(line["default_qty"]):
            A.fail("固定收费数量不能更改。")
        source = item(line["item_code"])
        if source.disabled:
            A.fail("本次关联收费项目已停用，请核实后处理。")
        chosen.append((line, source, qty))
    prices = current_prices(
        [frappe._dict(name=source.name, stock_uom=source.stock_uom) for _, source, _ in chosen],
        data.get("price_list"),
        session.start_date,
        diagnostics=True,
    )
    rows = []
    price_periods = {}
    for line, source, qty in chosen:
        price = prices[source.name]
        if price["status"] != "priced":
            A.fail("关联收费项目缺少唯一有效价格，不能按零元补齐。")
        price_periods[price["name"]] = {
            field: str(price.get(field) or "") for field in ("valid_from", "valid_upto")
        }
        rows.append(
            dict(
                item_code=source.name,
                uom=line["uom"],
                qty=str(qty),
                rate=price["amount"],
                currency=price["currency"],
                reference_dt="Therapy Session",
                reference_dn=session.name,
                rehab_order=order.name,
                rehab_charge_scheme=order.rehab_charge_scheme,
                rehab_charge_line=line["key"],
                rehab_charge_price=price["name"],
            )
        )
    if not rows:
        A.fail("请选择本次实际发生的收费明细。")
    result = {
        "rows": rows,
        "pricing_date": str(session.start_date),
        "price_periods": price_periods,
        "company": order.company,
        "patient": order.patient,
        "price_list": data["price_list"],
    }
    from rehab.guards import validate_sales_invoice

    # A preview uses the same clinical/source checks as a saved invoice.
    invoice = frappe.get_doc(
        dict(
            doctype="Sales Invoice",
            company=order.company,
            patient=order.patient,
            selling_price_list=data["price_list"],
            currency=rows[0]["currency"],
            items=[dict(row, price_list_rate=row["rate"]) for row in rows],
        )
    )
    validate_sales_invoice(invoice)
    if data.get("execution_queue"):
        result["execution_queue"] = True
    return A.no_store(result | {"confirmation": digest(result)})


@collection.collection_endpoint(allow_guest=True, methods=["POST"])
def create_session_invoice(data):
    data = A.payload(data, {"session", "price_list", "selections", "confirmation", "execution_queue", "request_id"}).copy()
    from rehab import execution_charge_receipts as receipts

    request = data.pop("request_id", None)
    if request:
        A.require("Sales Invoice", "read")
        A.require("Sales Invoice", "create")
        A.checked("Therapy Session", data.get("session"))
        identifier, fingerprint, previous = receipts.begin("draft", request, data)
        if previous:
            result, scope = previous
            if not frappe.db.exists("Sales Invoice", result["name"]):
                A.fail("原请求生成的草稿已撤回，请重新预览收费。", frappe.TimestampMismatchError)
            invoice = A.checked("Sales Invoice", result["name"])
            if not receipts.matches(scope, invoice, data["session"]):
                A.fail("原请求生成的草稿已撤回，请重新预览收费。", frappe.TimestampMismatchError)
            return A.no_store(result)
    checked = preview_session({key: value for key, value in data.items() if key != "confirmation"})
    if not data.get("confirmation") or data["confirmation"] != checked["confirmation"]:
        A.fail("医嘱或价格已变化，请重新预览确认。", frappe.TimestampMismatchError)
    patient = A.checked("Patient", checked["patient"])
    if not patient.customer:
        A.fail("患者尚未关联原生客户，请先维护患者收费资料。")
    rows = checked["rows"]
    invoice = frappe.get_doc(
        dict(
            doctype="Sales Invoice",
            patient=patient.name,
            customer=patient.customer,
            company=checked["company"],
            selling_price_list=checked["price_list"],
            currency=rows[0]["currency"],
            items=[dict(row, price_list_rate=row["rate"]) for row in rows],
        )
    )
    invoice.insert()
    result = {"name": invoice.name, "document": invoice.name, "status": "Draft"}
    if request:
        receipts.record("draft", identifier, fingerprint, invoice, data["session"], result)
    return A.no_store(result)


@collection.collection_endpoint(allow_guest=True, methods=["GET"])
def get_session_lines(session):
    A.require("Sales Invoice", "create")
    doc = A.checked("Therapy Session", session)
    if doc.docstatus != 1:
        A.fail("请选择已提交的实际治疗记录。")
    order = A.checked("Rehab Order", doc.rehab_order)
    lines = mapped_lines(order)
    if lines is None:
        A.fail("此医嘱使用历史单项收费方式。")
    from rehab.charge_catalog_api import item

    for line in lines:
        item(line["item_code"])
    return A.no_store({"lines": lines, "order": order.name, "company": order.company})
