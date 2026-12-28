"""Submit rehabilitation invoices and record settlement against the native ledger."""

from datetime import date
from decimal import Decimal

import frappe
from rehab import execution_charge_scope as collection
from frappe.utils import flt, getdate, nowdate

from rehab import charge_access as A, execution_charge_receipts as receipts
from rehab.assessment_rules import digest
from rehab.billing_v11_api import billing_atomic
from rehab.execution_charging import INVOICE, SESSION, task_matches

PAYMENT = "Payment Entry"
ROW_FIELDS = ("item_code", "item_name", "qty", "uom", "rate", "amount", "reference_dt",
              "reference_dn", "rehab_order", "rehab_charge_line", "rehab_charge_price")
FIELDS = ("company", "patient", "customer", "currency", "posting_date", "is_return", "items",
          "selling_price_list", "grand_total", "rounded_total", "outstanding_amount", "debit_to")
RIGHTS = {"submit": (INVOICE, "submit"), "withdraw": (INVOICE, "delete"),
          "credit": (INVOICE, "create"), "receive": (PAYMENT, "create"), "refund": (PAYMENT, "create"),
          "offset": ("Payment Reconciliation", "read")}


def money(value):
    return Decimal(str(value or 0))


def invoice_total(invoice):
    return money(invoice.rounded_total or invoice.grand_total)


def invoice_for(name, session, lock=False):
    invoice = A.checked(INVOICE, name, lock=lock)
    if not set(FIELDS).issubset(A.fields(INVOICE, FIELDS)):
        A.fail("当前账号缺少收费详情所需字段的读取权限。", frappe.PermissionError)
    if not set(ROW_FIELDS).issubset(A.fields("Sales Invoice Item", ROW_FIELDS, parent=INVOICE)):
        A.fail("当前账号缺少收费明细所需字段的读取权限。", frappe.PermissionError)
    if (invoice.is_return or not invoice.items or (invoice.patient, invoice.company) != (session.patient, session.company)
            or any((row.reference_dt, row.reference_dn, row.rehab_order) != (SESSION, session.name, session.rehab_order)
                   for row in invoice.items)):
        A.fail("请选择完整关联同一次治疗的原收费单。")
    return invoice


def settlement_entries(invoice, *, lock=False):
    args = (invoice.name, invoice.company, invoice.customer)
    # Mutations read committed ledger rows after taking the invoice lock.
    lock_clause = " lock in share mode" if lock else ""
    payments = frappe.db.sql(
        """select p.name,p.payment_type,p.posting_date,r.reference_name,abs(sum(r.allocated_amount)) as amount
           from `tabPayment Entry Reference` r join `tabPayment Entry` p on p.name=r.parent
           where r.reference_doctype='Sales Invoice' and (r.reference_name=%s or
                (p.payment_type='Pay' and exists(select 1 from `tabSales Invoice` c
                 where c.name=r.reference_name and c.return_against=%s and c.is_return=1 and c.docstatus=1)))
             and p.company=%s and p.party_type='Customer' and p.party=%s and p.docstatus=1
           group by p.name,p.payment_type,p.posting_date,r.reference_name order by p.posting_date,p.name""" + lock_clause,
        (invoice.name, *args), as_dict=True,
    )
    credits = frappe.db.sql(
        """select p.name,p.posting_date,p.grand_total,p.rounded_total,p.outstanding_amount,
                  i.sales_invoice_item as original_item,i.qty
           from `tabSales Invoice` p join `tabSales Invoice Item` i on i.parent=p.name
           where p.return_against=%s and p.company=%s and p.customer=%s and p.docstatus=1 and p.is_return=1
           order by p.posting_date,p.name,i.idx""" + lock_clause, args, as_dict=True,
    )
    return payments, credits


def balance(invoice, *, lock=False):
    payments, credits = settlement_entries(invoice, lock=lock)
    received = sum((money(row.amount) for row in payments if row.payment_type == "Receive"), Decimal(0))
    refunded = sum((money(row.amount) for row in payments if row.payment_type == "Pay"), Decimal(0))
    credited = {row.name: abs(invoice_total(row)) for row in credits}
    open_credits = {row.name: -money(row.outstanding_amount) for row in credits if row.outstanding_amount < 0}
    remaining = {row.name: money(row.qty) for row in invoice.items}
    for row in credits:
        if row.original_item in remaining:
            remaining[row.original_item] += money(row.qty)
    return dict(payments=payments, credits=credits, received=received, refunded=refunded,
                credited=credited, open_credits=open_credits, remaining=remaining,
                outstanding=money(invoice.outstanding_amount))


def refundable(invoice, figures):
    if figures["outstanding"] > 0:
        return {}
    sources = figures["open_credits"].copy()
    if figures["outstanding"] < 0 and figures["credited"]:
        sources[invoice.name] = -figures["outstanding"]
    return sources


def account_currency(invoice):
    return frappe.db.get_value("Account", invoice.debit_to, "account_currency") or invoice.currency


def payment_modes(invoice):
    if not A.can("Mode of Payment", "select") and not A.can("Mode of Payment", "read"):
        return []
    options = A.query("Mode of Payment", fields=["name"], filters={"enabled": 1}, limit=100)
    modes = {}
    currency = account_currency(invoice)
    for row in options:
        account = frappe.db.get_value("Mode of Payment Account", {"parent": row.name, "company": invoice.company},
                                      "default_account")
        meta = frappe.db.get_value("Account", account, ["name", "company", "account_type", "account_currency",
                                                       "is_group", "disabled"], as_dict=True) if account else None
        if (meta and meta.company == invoice.company and meta.account_type in ("Cash", "Bank")
                and meta.account_currency == currency and not meta.is_group and not meta.disabled
                and (A.can("Account", "select") or A.can("Account", "read"))
                and A.query("Account", fields=["name"], filters={"name": account}, limit=1)):
            modes[row.name] = (account, meta.account_type == "Bank")
    return modes


def available(invoice, figures):
    if invoice.docstatus == 0:
        actions = []
        if A.can(INVOICE, "write", invoice) and A.can(INVOICE, "submit", invoice):
            actions.append("submit")
        if A.can(INVOICE, "delete", invoice):
            actions.append("withdraw")
        return actions
    if invoice.docstatus != 1:
        return []
    actions = []
    if (collection.can_reverse(invoice.company) and any(qty > 0 for qty in figures["remaining"].values())
            and all(A.can(INVOICE, right) for right in ("create", "write", "submit"))):
        actions.append("credit")
    if figures["outstanding"] > 0 and figures["open_credits"]:
        if collection.can_reverse(invoice.company) and A.can(*RIGHTS["offset"]) and all(A.can("Journal Entry", right) for right in ("create", "write", "submit")):
            actions.append("offset")
        return actions
    if all(A.can(PAYMENT, right) for right in ("create", "write", "submit")):
        if figures["outstanding"] > 0:
            actions.append("receive")
        if collection.can_reverse(invoice.company) and refundable(invoice, figures) and figures["received"] > figures["refunded"]:
            actions.append("refund")
    return actions


def version(invoice, figures):
    return digest([str(invoice.modified), str(figures["outstanding"]), str(figures["received"]),
                   str(figures["refunded"]), {key: str(value) for key, value in figures["remaining"].items()},
                   {key: str(value) for key, value in figures["open_credits"].items()}])


def references(doctype, names):
    if not names or not A.can(doctype, "read"):
        return set()
    return {row.name for row in A.query(doctype, fields=["name"], filters={"name": ["in", sorted(names)]}, limit=None)}


def visible_price_periods(invoice):
    """Read only the linked, visible catalogue periods. Never reprice historical lines."""
    sources = {(row.rehab_charge_price, row.item_code, row.uom)
               for row in invoice.items if row.rehab_charge_price}
    fields = ["valid_from", "valid_upto", "item_code", "uom", "price_list", "currency"]
    if not sources or not A.can("Item Price", "read") or set(A.fields("Item Price", fields)) != set(fields):
        return {}
    rows = A.query("Item Price", fields=["name", *fields], limit=None, filters={
        "name": ["in", sorted({key for key, _, _ in sources})],
        "price_list": invoice.selling_price_list, "currency": invoice.currency,
    })
    return {
        row.name: dict(valid_from=str(row.valid_from or ""), valid_upto=str(row.valid_upto or ""))
        for row in rows if (row.name, row.item_code, row.uom) in sources
    }


@collection.collection_endpoint(methods=["GET"])
def detail(name, session):
    source = A.checked(SESSION, session)
    invoice = invoice_for(name, source)
    figures = balance(invoice)
    actions = available(invoice, figures)
    modes = payment_modes(invoice) if {"receive", "refund"}.intersection(actions) else {}
    visible_payments = references(PAYMENT, {row.name for row in figures["payments"]})
    visible_credits = references(INVOICE, set(figures["credited"]))
    credit_dates = {row.name: str(row.posting_date) for row in figures["credits"]}
    cash = max(Decimal(0), figures["received"] - figures["refunded"])
    refund_sources = {key: min(cash, value) for key, value in refundable(invoice, figures).items()
                      if key == invoice.name or key in visible_credits}
    info = {field: invoice.get(field) for field in
            ("name", "customer", "company", "currency", "selling_price_list", "docstatus")}
    info.update(posting_date=str(invoice.posting_date), total=str(invoice_total(invoice)),
                balance_currency=account_currency(invoice), outstanding=str(max(figures["outstanding"], 0)),
                received=str(figures["received"]), refunded=str(figures["refunded"]),
                refundable=str(min(cash, sum(refund_sources.values()))),
                credited=str(sum(figures["credited"].values())), version=version(invoice, figures))
    items = [dict(
        name=row.name, item_code=row.item_code, item_name=row.item_name, qty=str(row.qty),
        rate=str(row.rate), amount=str(row.amount), uom=row.uom,
        available_return_qty=str(figures["remaining"][row.name]), price_reference=row.rehab_charge_price,
    ) for row in invoice.items]
    return A.no_store(dict(invoice=info, items=items, actions=actions,
        price_periods=visible_price_periods(invoice),
        pricing_date=str(source.start_date) if source.start_date and A.fields(SESSION, ["start_date"]) else None,
        modes=[dict(value=mode, label=mode, needs_reference=needs) for mode, (_, needs) in modes.items()],
        payments=[dict(name=row.name, kind=row.payment_type, amount=str(row.amount), date=str(row.posting_date))
                  for row in figures["payments"] if row.name in visible_payments],
        credits=[dict(name=key, amount=str(figures["credited"][key]), date=credit_dates[key])
                 for key in credit_dates if key in visible_credits],
        refund_sources=[dict(value=key, label=key, maximum=str(value)) for key, value in refund_sources.items() if value],
        offset_sources=[dict(value=key, label=key) for key in figures["open_credits"] if key in visible_credits],
        history=receipts.history(invoice, source.name, visible_payments | visible_credits | {invoice.name}),
        today=nowdate()))


def make_payment(invoice, figures, data, refund, *, voucher=None):
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

    mode = A.text(data.get("mode"))
    account, needs_reference = payment_modes(invoice).get(mode, (None, False))
    if not account:
        A.fail("请选择有权限且已配置同币种收付款科目的方式。")
    amount = A.number(data.get("amount"), True)
    voucher = voucher or invoice
    available_amount = (min(-money(voucher.outstanding_amount), figures["received"] - figures["refunded"])
                        if refund else figures["outstanding"])
    if amount > available_amount:
        A.fail("金额超过当前未收或可退款余额，请刷新单据。")
    reference = A.text(data.get("reference") or "", 140, empty=not needs_reference)
    if reference and frappe.db.sql(
        """select p.name from `tabPayment Entry` p join `tabPayment Entry Reference` r on r.parent=p.name
           where r.reference_doctype='Sales Invoice' and r.reference_name=%s and p.docstatus!=2
             and p.payment_type=%s and p.mode_of_payment=%s and p.reference_no=%s limit 1 for update""",
        (voucher.name, "Pay" if refund else "Receive", mode, reference),
    ):
        A.fail("这笔流水已经登记，请先核对原付款凭证。")
    try:
        transaction_date = date.fromisoformat(A.text(data.get("payment_date"), 10))
    except ValueError:
        A.fail("实际收付款日期无效。")
    if transaction_date > getdate():
        A.fail("实际收付款日不能晚于当前日期。")
    payment = get_payment_entry(INVOICE, voucher.name, bank_account=account,
                                payment_type="Pay" if refund else "Receive",
                                reference_date=transaction_date)
    if payment.deductions or payment.get("taxes"):
        A.fail("该单据带有付款折扣、税费或扣减，请使用原生付款凭证核对。")
    payment.mode_of_payment = mode
    payment.reference_no = reference or None
    payment.reference_date = transaction_date
    payment.paid_amount = payment.received_amount = float(amount)
    if money(flt(payment.paid_amount, payment.precision("paid_amount"))) != amount:
        A.fail("金额的小数位超出当前币种精度。")
    remaining = amount
    for line in payment.references:
        allocated = min(remaining, abs(money(line.allocated_amount)))
        line.allocated_amount = float(-allocated if refund else allocated)
        remaining -= allocated
    payment.set("references", [row for row in payment.references if row.allocated_amount])
    if remaining:
        A.fail("付款计划与本次金额不一致，请核对原收费单。")
    payment.insert()
    payment.submit()
    return payment.name


def prepare_credit(invoice, figures, data):
    from erpnext.controllers.sales_and_purchase_return import make_return_doc

    selected = frappe.parse_json(data.get("quantities"))
    if not isinstance(selected, dict) or not selected or set(selected) - set(figures["remaining"]):
        A.fail("请选择本单可退费的原收费明细。")
    quantities = {key: A.number(value, True) for key, value in selected.items()}
    if any(value > figures["remaining"][key] for key, value in quantities.items()):
        A.fail("本次退费数量超过原明细的剩余可退数量。")
    original = {row.name: row for row in invoice.items}
    credit = make_return_doc(INVOICE, invoice.name)
    rows = []
    for row in credit.items:
        key = row.sales_invoice_item
        if key not in quantities:
            continue
        row.qty = -float(quantities[key])
        if money(flt(row.qty, row.precision("qty"))) != -quantities[key]:
            A.fail("退费数量的小数位超出原项目精度。")
        for field in ("reference_dt", "reference_dn", "rehab_order", "rehab_charge_line", "rehab_charge_price",
                      "rehab_charge_scheme"):
            row.set(field, original[key].get(field))
        rows.append(row)
    if len(rows) != len(quantities):
        A.fail("原生贷项单没有完整带出所选原明细。")
    credit.set("items", rows)
    credit.set("payments", [])
    credit.set("advances", [])
    credit.set("payment_schedule", [])
    credit.is_pos = credit.update_stock = credit.update_outstanding_for_self = 0
    credit.allocate_advances_automatically = 0
    credit.posting_date = nowdate()
    credit.run_method("calculate_taxes_and_totals")
    amount = abs(invoice_total(credit))
    preview = dict(amount=str(amount), currency=credit.currency,
                   confirmation=digest([invoice.name, version(invoice, figures),
                                        {key: str(value) for key, value in quantities.items()}, str(amount)]))
    return credit, preview


@collection.collection_endpoint(methods=["POST"])
def preview_credit(data):
    data = A.payload(data, {"name", "session", "version", "quantities"})
    invoice = invoice_for(data.get("name"), A.checked(SESSION, data.get("session")))
    figures = balance(invoice)
    if data.get("version") != version(invoice, figures):
        A.fail("收费单已变化，请刷新后重新确认。", frappe.TimestampMismatchError)
    if "credit" not in available(invoice, figures):
        A.fail("当前单据状态或账号权限不允许退费。", frappe.PermissionError)
    _, preview = prepare_credit(invoice, figures, data)
    return A.no_store(preview)


def credit_source(invoice, source, name):
    credit = A.checked(INVOICE, name, lock=True)
    if ((credit.docstatus, credit.is_return, credit.return_against, credit.company, credit.customer, credit.debit_to)
            != (1, 1, invoice.name, invoice.company, invoice.customer, invoice.debit_to)
            or credit.patient != source.patient or not credit.items
            or any((row.reference_dt, row.reference_dn) != (SESSION, source.name) for row in credit.items)):
        A.fail("该贷项单与当前收费来源不一致。")
    return credit


def offset_credit(invoice, credit):
    reconciliation = frappe.new_doc("Payment Reconciliation")
    reconciliation.company = invoice.company
    reconciliation.party_type = "Customer"
    reconciliation.party = invoice.customer
    reconciliation.receivable_payable_account = invoice.debit_to
    reconciliation.get_unreconciled_entries()
    invoices = [row.as_dict() for row in reconciliation.invoices
                if row.invoice_type == INVOICE and row.invoice_number == invoice.name]
    payments = [row.as_dict() for row in reconciliation.payments
                if row.reference_type == INVOICE and row.reference_name == credit.name]
    if len(invoices) != 1 or len(payments) != 1:
        A.fail("当前贷项与应收不符合原生核销条件，请重新核对。")
    reconciliation.allocate_entries(dict(invoices=invoices, payments=payments))
    if len(reconciliation.allocation) != 1:
        A.fail("未能生成唯一的贷项核销明细。")
    reconciliation.reconcile()
    return credit.name


@collection.collection_endpoint(methods=["POST"])
@billing_atomic
def command(data):
    data = A.payload(data, {"name", "session", "action", "version", "request_id", "reason",
                            "mode", "amount", "reference", "payment_date", "quantities",
                            "confirmation", "credit_note"}).copy()
    action, name = A.text(data.get("action"), 20), A.text(data.get("name"))
    if action not in RIGHTS:
        A.fail("收费办理动作无效。")
    source = A.checked(SESSION, data.get("session"))
    if action in ("credit", "refund", "offset") and not collection.can_reverse(source.company):
        A.fail("该操作需要按人授予退款审批权限。", frappe.PermissionError)
    A.require(INVOICE, "read")
    A.require(*RIGHTS[action])
    identifier, fingerprint, previous = receipts.begin(action, data.pop("request_id", None), data)
    if previous:
        result, scope = previous
        if action != "withdraw":
            invoice = invoice_for(name, source)
            if not receipts.matches(scope, invoice, source.name):
                A.fail("原请求关联的收费单已变更，请重新核对。", frappe.TimestampMismatchError)
        return A.no_store(result)
    invoice = invoice_for(name, source, lock=True)
    figures = balance(invoice, lock=True)
    if data.get("version") != version(invoice, figures):
        A.fail("收费单或余额已变化，请刷新后重新确认。", frappe.TimestampMismatchError)
    if action not in available(invoice, figures):
        A.fail("当前单据状态或账号权限不允许这项操作。", frappe.PermissionError)
    reason = A.text(data.get("reason") or "", 300, empty=action not in ("withdraw", "credit", "refund"))
    document = name
    if action == "submit":
        from rehab.execution_charging import assert_reviewable

        task = frappe.get_doc("Rehab Treatment Task", source.rehab_treatment_task)
        if not task_matches(task, source):
            A.fail("治疗任务未完成或与收费来源不一致。")
        assert_reviewable(source)
        invoice.submit()
    elif action == "withdraw":
        invoice.delete()
    elif action == "credit":
        credit, preview = prepare_credit(invoice, figures, data)
        if data.get("confirmation") != preview["confirmation"]:
            A.fail("退费金额已变化，请重新预览确认。", frappe.TimestampMismatchError)
        credit.insert()
        if abs(invoice_total(credit)) != money(preview["amount"]):
            A.fail("原生贷项单金额与已确认的退费金额不一致。")
        credit.submit()
        document = credit.name
    elif action == "offset":
        note = A.text(data.get("credit_note"))
        if note not in figures["open_credits"]:
            A.fail("请选择有余额的本单贷项。")
        document = offset_credit(invoice, credit_source(invoice, source, note))
    elif action == "refund":
        note = A.text(data.get("credit_note"))
        if note not in refundable(invoice, figures):
            A.fail("请选择可实际退款的本单凭证。")
        voucher = invoice if note == invoice.name else credit_source(invoice, source, note)
        document = make_payment(invoice, figures, data, True, voucher=voucher)
    else:
        document = make_payment(invoice, figures, data, False)
    result = dict(name=name, action=action, document=document)
    receipts.record(action, identifier, fingerprint, invoice, source.name, result, reason)
    return A.no_store(result)
