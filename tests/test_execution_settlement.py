"""Exercise the treatment settlement boundary without a live ledger."""

import sys
from datetime import date, datetime
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest


class Invalid(Exception):
    pass


def throw(message, error=Invalid):
    raise error(message)


@pytest.fixture
def api(monkeypatch):
    frappe = ModuleType("frappe")
    frappe.whitelist = lambda **_: lambda function: function
    frappe.PermissionError = Invalid
    frappe.TimestampMismatchError = Invalid
    frappe.db = Mock()
    utils = ModuleType("frappe.utils")
    utils.flt = round
    utils.getdate = lambda: date(2026, 11, 20)
    utils.nowdate = lambda: "2026-11-20"
    access = SimpleNamespace(
        fail=throw, text=lambda value, *args, **kwargs: value,
        number=lambda value, *args: Decimal(str(value)),
    )
    modules = {
        "frappe": frappe, "frappe.utils": utils, "rehab.charge_access": access,
        "rehab.execution_charge_receipts": Mock(),
        "rehab.billing_v11_api": SimpleNamespace(billing_atomic=lambda function: function),
        "rehab.execution_charging": SimpleNamespace(
            INVOICE="Sales Invoice", SESSION="Therapy Session", task_matches=lambda *_: True),
    }
    import rehab

    for key, value in modules.items():
        monkeypatch.setitem(sys.modules, key, value)
        if key.startswith("rehab."):
            monkeypatch.setattr(rehab, key.split(".")[1], value, raising=False)
    filename = Path(__file__).parents[1] / "rehab" / "execution_settlement.py"
    spec = spec_from_file_location("settlement_under_test", filename)
    result = module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def test_periods_only_for_visible_matching_sources(api):
    invoice = SimpleNamespace(items=[SimpleNamespace(rehab_charge_price="P", item_code="I", uom="Nos")],
                              currency="CNY", selling_price_list="Standard Selling")
    row = SimpleNamespace(name="P", item_code="I", uom="Nos", valid_from=date(2026, 12, 22),
                          valid_upto=date(2026, 12, 31))
    api.A.query = Mock(return_value=[row])
    api.A.can = lambda *_: False
    assert api.visible_price_periods(invoice) == {}
    api.A.can = lambda *_: True
    api.A.fields = lambda *_: ["valid_from"]
    assert api.visible_price_periods(invoice) == {}
    api.A.query.assert_not_called()
    api.A.fields = lambda _, names: names
    assert api.visible_price_periods(invoice) == {
        "P": {"valid_from": "2026-12-22", "valid_upto": "2026-12-31"}}
    row.item_code = "OTHER"
    assert api.visible_price_periods(invoice) == {}


def test_receipt_requires_native_rights_and_credit_also_needs_individual_approval(api, monkeypatch):
    monkeypatch.setattr(api.collection, "can_reverse", lambda company: False)
    invoice = SimpleNamespace(docstatus=1, company='Hospital A')
    figures = dict(remaining={"line": Decimal("1")}, outstanding=Decimal("12"),
                   credited={}, open_credits={}, received=Decimal(0), refunded=Decimal(0))
    basic_rights = {("Sales Invoice", "create"), ("Sales Invoice", "read")}
    api.A.can = lambda doctype, right, *args: (doctype, right) in basic_rights
    assert api.available(invoice, figures) == []
    basic_rights.update({("Payment Entry", "create"), ("Payment Entry", "write"), ("Payment Entry", "submit")})
    assert api.available(invoice, figures) == ["receive"]
    basic_rights.add(("Sales Invoice", "submit"))
    assert api.available(invoice, figures) == ["receive"]
    basic_rights.add(("Sales Invoice", "write"))
    assert api.available(invoice, figures) == ["receive"]
    monkeypatch.setattr(api.collection, "can_reverse", lambda company: company == 'Hospital A')
    assert api.available(invoice, figures) == ["credit", "receive"]
    invoice.company = "Hospital B"
    assert api.available(invoice, figures) == ["receive"]


def test_prior_credits_and_refunds_are_counted_from_native_references(api, monkeypatch):
    invoice = SimpleNamespace(outstanding_amount="-6", items=[SimpleNamespace(name="fee-a", qty=2)])
    payments = [SimpleNamespace(payment_type=kind, amount=amount)
                for kind, amount in [("Receive", 18), ("Receive", 12), ("Pay", 4)]]
    credits = [SimpleNamespace(name="credit-1", original_item="fee-a", qty=-1,
                               rounded_total=0, grand_total=-10, outstanding_amount=-6)]
    monkeypatch.setattr(api, "settlement_entries", lambda _, *, lock: (payments, credits))
    result = api.balance(invoice)
    assert result["received"] == 30
    assert result["refunded"] == 4
    assert result["outstanding"] == -6
    assert result["credited"] == {"credit-1": 10}
    assert result["open_credits"] == {"credit-1": 6}
    assert result["remaining"] == {"fee-a": 1}


def test_split_receipt_allocates_only_the_confirmed_amount(api, monkeypatch):
    payment = Mock()
    payment.name = "PAY-1"
    payment.references = [SimpleNamespace(allocated_amount=10), SimpleNamespace(allocated_amount=15)]
    payment.deductions = []
    payment.get.return_value = None
    payment.precision.return_value = 2
    mapping = Mock(return_value=payment)
    monkeypatch.setitem(sys.modules,
                        "erpnext.accounts.doctype.payment_entry.payment_entry",
                        SimpleNamespace(get_payment_entry=mapping))
    monkeypatch.setattr(api, "payment_modes", lambda _: {"Cash": ("cash", False)})
    invoice = SimpleNamespace(name="INV-1")
    data = {"mode": "Cash", "amount": "15", "payment_date": "2026-11-20"}
    assert api.make_payment(invoice, {"outstanding": Decimal(25)}, data, False) == "PAY-1"
    assert payment.paid_amount == payment.received_amount == 15
    assert [row.allocated_amount for row in payment.references] == [10, 5]
    payment.insert.assert_called_once()
    payment.submit.assert_called_once()


def test_refund_cannot_exceed_cash_received_after_previous_refunds(api, monkeypatch):
    mapping = Mock()
    monkeypatch.setitem(sys.modules,
                        "erpnext.accounts.doctype.payment_entry.payment_entry",
                        SimpleNamespace(get_payment_entry=mapping))
    monkeypatch.setattr(api, "payment_modes", lambda _: {"Cash": ("cash", False)})
    figures = dict(outstanding=Decimal(-15), received=Decimal(12), refunded=Decimal(4))
    with pytest.raises(Invalid, match="余额"):
        api.make_payment(SimpleNamespace(name="INV-1", outstanding_amount=-15), figures,
                         {"mode": "Cash", "amount": "9", "payment_date": "2026-11-20"}, True)
    mapping.assert_not_called()


def test_cross_day_finance_validates_the_actual_service_date(api, monkeypatch):
    utils = sys.modules["frappe.utils"]
    utils.now_datetime = lambda: datetime(2026, 11, 21, 9)
    utils.getdate = lambda value=None: date.fromisoformat(value) if value else date(2026, 11, 21)
    sys.modules["frappe"].throw = throw
    order = dict(submitted_at="2026-11-20 08:00:00", reviewed_at="2026-11-20 09:00:00",
                 start_date="2026-11-20", end_date="2026-11-20")
    sys.modules["frappe"].get_doc = lambda *_args, **_kwargs: SimpleNamespace(
        get=order.get, check_permission=lambda _: None,
    )
    monkeypatch.setitem(sys.modules, "rehab.state", SimpleNamespace(authorization_error=lambda _: None))
    monkeypatch.setitem(sys.modules, "rehab.prescription_rules",
                        SimpleNamespace(execution_schema_error=lambda _: None))
    file = Path(__file__).parents[1] / "rehab" / "eligibility.py"
    spec = spec_from_file_location("settlement_eligibility_under_test", file)
    eligibility = module_from_spec(spec)
    spec.loader.exec_module(eligibility)
    assert eligibility.assert_authorized_order("ORDER-1", service_at=datetime(2026, 11, 20, 10))
    with pytest.raises(Invalid, match="超出医嘱有效日期"):
        eligibility.assert_authorized_order("ORDER-1", service_at=datetime(2026, 11, 21, 8))
    with pytest.raises(Invalid, match="已超过有效日期"):
        eligibility.assert_authorized_order("ORDER-1")
