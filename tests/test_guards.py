"""Boundary tests using a tiny DB fake, without Frappe or patient fixtures.

The fake eligibility service models valid/invalid CA evidence; cryptographic and
workflow tests belong to eligibility. These tests exercise every guard route,
the locked authorization call, retained provenance, and bypass attempts.
"""

import copy
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class ValidationError(Exception):
    pass


class Doc(dict):
    __getattr__ = dict.get

    def __setattr__(self, name, value):
        self[name] = value


class FakeFrappe(types.ModuleType):
    def __init__(self):
        super().__init__("frappe")
        self._ = lambda message: message
        self.records = {}
        self.db = self
        self.qb = types.SimpleNamespace(get_query=self.get_query)
        self.authorization_calls = []
        self.events = []
        self.ca_configured = True

    def throw(self, message, **kwargs):
        raise ValidationError(message)

    def add(self, doctype, **fields):
        record = Doc(doctype=doctype, **fields)
        self.records[doctype, record.name] = record
        return record

    def exists(self, doctype, name):
        return (doctype, name) in self.records

    def table_exists(self, doctype):
        return False

    def get_doc(self, doctype, name, **kwargs):
        if not kwargs.get("for_update"):
            raise AssertionError("References must be read fresh and locked")
        try:
            return copy.deepcopy(self.records[doctype, name])
        except KeyError:
            raise ValidationError("Missing source document") from None

    def get_all(self, doctype, filters, fields, **kwargs):
        if doctype == "Therapy Session":
            self.events.append("count")
            if not kwargs.get("for_update"):
                raise AssertionError("Session capacity requires a current locking read")
            if not self.authorization_calls or not self.authorization_calls[-1][1].get("lock"):
                raise AssertionError("Session count must follow locked authorization")
        return [Doc({field: record.get(field) for field in fields})
                for (dt, _), record in self.records.items()
                if dt == doctype and self.matches(record, filters)]

    def get_query(self, doctype, *, filters, fields, for_update, ignore_permissions):
        if not for_update or not ignore_permissions:
            raise AssertionError("Capacity must lock all matching sessions regardless of user visibility")
        return types.SimpleNamespace(
            run=lambda as_dict: self.get_all(doctype, filters, fields, for_update=for_update)
        )

    def count(self, doctype, filters):
        self.events.append("count")
        if not self.authorization_calls or not self.authorization_calls[-1][1].get("lock"):
            raise AssertionError("Session count must follow locked authorization")
        return sum(dt == doctype and self.matches(record, filters)
                   for (dt, _), record in self.records.items())

    @staticmethod
    def matches(record, filters):
        for field, condition in filters.items():
            if isinstance(condition, list):
                operator, value = condition
                if operator == "in" and record.get(field) not in value:
                    return False
                if operator == "!=" and record.get(field) == value:
                    return False
            elif record.get(field) != condition:
                return False
        return True

    def authorize(self, name, **kwargs):
        self.authorization_calls.append((name, kwargs))
        self.events.append("lock_order")
        if not kwargs.get("lock"):
            raise AssertionError("Authorization must lock the clinical order")
        order = self.records.get(("Rehab Order", name))
        if not self.ca_configured or not order or order.get("status") != "Authorized" or not order.get("signature_verified"):
            raise ValidationError("CA not verified")
        for field in ("patient", "company", "therapy_type"):
            if order.get(field) != kwargs[field]:
                raise ValidationError("Order context mismatch")
        return copy.deepcopy(order)


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.frappe = FakeFrappe()
        eligibility = types.ModuleType("rehab.eligibility")
        eligibility.assert_authorized_order = self.frappe.authorize
        hold = types.ModuleType('rehab.treatment_hold_api')
        self.hold_calls = []
        hold.assert_allowed = lambda order, therapist, task: self.hold_calls.append((order.name, therapist, task))
        hold.assert_replanned = lambda order, task: None
        hold.assert_charge = lambda order, row: None
        hold.assert_interval = lambda order, therapist, task, start, end: None
        self.modules = patch.dict(sys.modules, {"frappe": self.frappe, "rehab.eligibility": eligibility,
                                                "rehab.treatment_hold_api": hold})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        path = Path(__file__).parents[1] / "rehab" / "guards.py"
        spec = importlib.util.spec_from_file_location("_rehab_guard_under_test", path)
        self.guards = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = self.guards
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(self.guards)
        self.order = self.frappe.add(
            "Rehab Order", name="O1", patient="P1", company="C1", therapy_type="T1",
            status="Authorized", signature_verified=1, sessions_planned=2,
            start_date="2026-01-01", end_date="2026-12-31",
        )
        self.frappe.add("Therapy Type", name="T1", item="I1")
        self.frappe.add("Therapy Type", name="T2", item="I2")
        self.frappe.add("Therapy Plan Template", name="TPL1", linked_item="PKG1", therapy_types=[Doc(therapy_type="T1")])
        self.plan = self.frappe.add(
            "Therapy Plan", name="PL1", patient="P1", company="C1", rehab_order="O1",
            therapy_plan_details=[Doc(therapy_type="T1")], therapy_plan_template="TPL1", docstatus=1,
        )

    def session(self, **overrides):
        result = Doc(
            name="NEW-SESSION", patient="P1", company="C1", therapy_type="T1",
            therapy_plan="PL1", rehab_order="O1", docstatus=0, start_date="2026-10-22",
        )
        result.update(overrides)
        return result

    def row(self, **overrides):
        result = Doc(name="NEW-ROW", item_code="I1", qty=1, rehab_order="O1")
        result.update(overrides)
        return result

    def invoice(self, row=None, **overrides):
        result = Doc(patient="P1", company="C1", customer="CUSTOMER1", items=[row or self.row()], is_return=0)
        result.update(overrides)
        return result

    def store_session(self, **overrides):
        record = self.session(**overrides)
        return self.frappe.add("Therapy Session", **record)

    def refund(self, **row_overrides):
        original_row = self.row(name="ORIGINAL-ROW", qty=2)
        self.frappe.add("Sales Invoice", name="ORIGINAL", docstatus=1, **self.invoice(original_row))
        row = self.row(qty=-1, sales_invoice_item="ORIGINAL-ROW", **row_overrides)
        return self.invoice(row, is_return=1, return_against="ORIGINAL")

    def test_all_session_hooks_lock_order_before_counting(self):
        for method in ("before_insert", "validate", "before_submit"):
            with self.subTest(method=method):
                self.guards.validate_therapy_session(self.session(), method)
                self.assertEqual(self.frappe.events[-2:], ["lock_order", "count"])
                self.assertEqual(self.hold_calls[-1], ('O1', None, None))

    def test_task_session_carries_the_verified_medical_department(self):
        from rehab.state import CURRENT_CONTENT_SCHEMA

        self.order.update(clinical_department="D1", content_schema=CURRENT_CONTENT_SCHEMA)
        self.frappe.add("Rehab Treatment Task", name="K", rehab_order="O1",
                        patient="P1", company="C1", department="D1")
        policy = types.SimpleNamespace(assert_session=lambda doc, order: None)
        with patch.dict(sys.modules, {"rehab.prescription_policy": policy}):
            for method in ("before_insert", "validate", "before_submit"):
                doc = self.session(rehab_treatment_task="K")
                self.guards.validate_therapy_session(doc, method)
                self.assertEqual(doc.department, "D1")

    def test_task_session_rejects_conflicting_departments(self):
        self.order.clinical_department = "D1"
        task = self.frappe.add("Rehab Treatment Task", name="K", rehab_order="O1",
                               patient="P1", company="C1", department="D1")
        for task_dept, session_dept in (("D1", "D2"), ("D2", None), (None, None)):
            task.department = task_dept
            with self.subTest(task_dept=task_dept, session_dept=session_dept):
                with self.assertRaisesRegex(ValidationError, "医疗科室"):
                    self.guards.validate_therapy_session(
                        self.session(rehab_treatment_task="K", department=session_dept)
                    )

    def test_ca_unconfigured_blocks_session_even_with_authorized_looking_order(self):
        self.frappe.ca_configured = False
        with self.assertRaisesRegex(ValidationError, "CA not verified"):
            self.guards.validate_therapy_session(self.session())

    def test_unverified_and_non_authorized_orders_block_sessions(self):
        for field, value in (("signature_verified", 0), ("status", "Awaiting Signature"), ("status", "Cancelled")):
            with self.subTest(field=field, value=value):
                old = self.order[field]
                self.order[field] = value
                with self.assertRaises(ValidationError):
                    self.guards.validate_therapy_session(self.session())
                self.order[field] = old

    def test_missing_or_mismatched_context_blocks_sessions(self):
        for field in ("patient", "company", "therapy_type", "rehab_order"):
            for value in (None, "OTHER"):
                with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                    self.guards.validate_therapy_session(self.session(**{field: value}))

    def test_plan_patient_company_order_or_therapy_substitutions_blocked(self):
        for field, value in (("patient", "P2"), ("company", "C2"), ("rehab_order", "O2"), ("therapy_plan_details", [Doc(therapy_type="T2")]), ("docstatus", 2)):
            with self.subTest(field=field):
                old = self.plan[field]
                self.plan[field] = value
                with self.assertRaises(ValidationError):
                    self.guards.validate_therapy_session(self.session())
                self.plan[field] = old

    def test_saved_session_clinical_identity_cannot_move(self):
        self.store_session()
        second_order = dict(self.order, name="O2")
        second_order.pop("doctype")
        self.frappe.add("Rehab Order", **second_order)
        with self.assertRaisesRegex(ValidationError, "不可更换"):
            self.guards.validate_therapy_session(self.session(rehab_order="O2"))
        with self.assertRaisesRegex(ValidationError, "不可更换"):
            self.guards.validate_therapy_session(self.session(therapy_plan=None))
        with self.assertRaisesRegex(ValidationError, "不可更换"):
            self.guards.validate_therapy_session(self.session(appointment="OTHER"))

    def test_saved_session_can_revalidate_without_double_count(self):
        self.order.sessions_planned = 1
        self.store_session()
        self.guards.validate_therapy_session(self.session())

    def test_drafts_and_submitted_sessions_both_reserve_order_capacity(self):
        self.store_session(name="S1", docstatus=0)
        self.store_session(name="S2", docstatus=1)
        with self.assertRaisesRegex(ValidationError, "次数已用完"):
            self.guards.validate_therapy_session(self.session())

    def test_cancelled_sessions_and_other_orders_do_not_consume_capacity(self):
        self.order.sessions_planned = 1
        self.store_session(name="S1", docstatus=2)
        self.store_session(name="S2", rehab_order="OTHER")
        self.guards.validate_therapy_session(self.session())

    def test_invalid_session_limit_and_outside_validity_are_rejected(self):
        for limit in (0, -1, 1.5, "NaN", "Infinity", "bad"):
            with self.subTest(limit=limit), self.assertRaises(ValidationError):
                self.order.sessions_planned = limit
                self.guards.validate_therapy_session(self.session())
        self.order.sessions_planned = 2
        for value in ("2025-12-31", "2027-01-01", "bad-date"):
            with self.subTest(date=value), self.assertRaises(ValidationError):
                self.guards.validate_therapy_session(self.session(start_date=value))

    def test_session_service_request_substitution_is_rejected(self):
        self.frappe.add("Service Request", name="SR1", patient="P1", company="C1", template_dt="Therapy Type", template_dn="T2", docstatus=1)
        with self.assertRaisesRegex(ValidationError, "项目与预约或服务请求不一致"):
            self.guards.validate_therapy_session(self.session(service_request="SR1"))

    def test_non_therapy_invoice_is_unaffected_even_without_patient_and_ca(self):
        self.frappe.ca_configured = False
        self.guards.validate_sales_invoice(self.invoice(self.row(item_code="OFFICE", rehab_order=None), patient=None))
        self.assertEqual(self.frappe.authorization_calls, [])

    def test_non_therapy_clinical_consultation_is_unaffected(self):
        self.frappe.add("Patient Appointment", name="A1", patient="P1", company="C1")
        self.guards.validate_sales_invoice(self.invoice(self.row(item_code="CONSULTATION", rehab_order=None, reference_dt="Patient Appointment", reference_dn="A1")))
        self.assertEqual(self.frappe.authorization_calls, [])

    def test_manual_mapped_therapy_item_is_authorized(self):
        self.guards.validate_sales_invoice(self.invoice())
        self.assertEqual(self.frappe.authorization_calls[0][0], "O1")

    def test_missing_order_and_patient_do_not_exempt_manual_therapy_items(self):
        for invoice in (self.invoice(self.row(rehab_order=None)), self.invoice(patient=None), self.invoice(company=None)):
            with self.subTest(invoice=invoice), self.assertRaises(ValidationError):
                self.guards.validate_sales_invoice(invoice)

    def test_zero_price_and_user_supplied_signature_fields_do_not_bypass_ca(self):
        self.frappe.ca_configured = False
        with self.assertRaises(ValidationError):
            self.guards.validate_sales_invoice(self.invoice(self.row(rate=0, amount=0, signature_verified=1, status="Authorized")))

    def test_ordinary_or_incomplete_reference_cannot_hide_therapy_item(self):
        for fields in ({"reference_dt": "Item", "reference_dn": "I1"}, {"reference_dn": "SECRET"}, {"reference_dt": "Patient Appointment", "reference_dn": "A1"}):
            self.frappe.add("Patient Appointment", name="A1", patient="P1", company="C1")
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                self.guards.validate_sales_invoice(self.invoice(self.row(**fields)))

    def test_item_substitution_with_therapy_reference_is_rejected(self):
        with self.assertRaisesRegex(ValidationError, "不能替换物料"):
            self.guards.validate_sales_invoice(self.invoice(self.row(item_code="OFFICE", reference_dt="Therapy Type", reference_dn="T1")))

    def test_ambiguous_item_requires_explicit_source_reference(self):
        self.frappe.add("Therapy Type", name="T3", item="I1")
        with self.assertRaisesRegex(ValidationError, "不明确"):
            self.guards.validate_sales_invoice(self.invoice())
        self.guards.validate_sales_invoice(self.invoice(self.row(reference_dt="Therapy Type", reference_dn="T1")))

    def test_session_invoice_infers_and_persists_verified_order(self):
        self.store_session(name="S1", docstatus=1)
        row = self.row(rehab_order=None, reference_dt="Therapy Session", reference_dn="S1")
        self.guards.validate_sales_invoice(self.invoice(row))
        self.assertEqual(row.rehab_order, "O1")

    def test_session_invoice_uses_frozen_mapping_without_a_native_therapy_item(self):
        self.frappe.records["Therapy Type", "T1"].item = None
        self.store_session(name="S1", docstatus=1)
        billing = types.ModuleType("rehab.charge_billing")
        billing.extra_item_codes = lambda codes, company: set()
        billing.accepts = lambda name, row: name == "O1" and row.item_code == "FROZEN"
        billing.validate_invoice = lambda invoice: None
        with patch.dict(sys.modules, {"rehab.charge_billing": billing}), patch.object(
            self.frappe, "table_exists", return_value=True
        ):
            row = self.row(item_code="FROZEN", rehab_order=None, reference_dt="Therapy Session", reference_dn="S1")
            self.guards.validate_sales_invoice(self.invoice(row))
            self.assertEqual(row.rehab_order, "O1")
            with self.assertRaisesRegex(ValidationError, "不能替换物料"):
                self.guards.validate_sales_invoice(self.invoice(Doc(row, item_code="OTHER")))
            with self.assertRaisesRegex(ValidationError, "尚未配置"):
                self.guards.validate_sales_invoice(self.invoice(Doc(row, reference_dt="Therapy Type", reference_dn="T1")))

    def test_session_invoice_cannot_replace_order_or_patient(self):
        self.store_session(name="S1", docstatus=1)
        for row, fields in ((self.row(rehab_order="O2", reference_dt="Therapy Session", reference_dn="S1"), {}), (self.row(reference_dt="Therapy Session", reference_dn="S1"), {"patient": "P2"})):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                self.guards.validate_sales_invoice(self.invoice(row, **fields))

    def test_unsubmitted_and_cancelled_sessions_cannot_be_invoiced(self):
        for status in (0, 2):
            with self.subTest(status=status), self.assertRaises(ValidationError):
                self.store_session(name="S1", docstatus=status)
                self.guards.validate_sales_invoice(self.invoice(self.row(reference_dt="Therapy Session", reference_dn="S1")))

    def test_plan_invoice_and_manual_template_both_require_authorization(self):
        for reference in (None, "Therapy Plan", "Therapy Plan Template"):
            row = self.row(item_code="PKG1")
            if reference:
                row.update(reference_dt=reference, reference_dn="PL1" if reference == "Therapy Plan" else "TPL1")
            self.guards.validate_sales_invoice(self.invoice(row))
        self.assertEqual(len(self.frappe.authorization_calls), 3)

    def test_multi_therapy_packages_are_blocked_until_per_line_authorization_exists(self):
        self.frappe.records["Therapy Plan Template", "TPL1"].therapy_types.append(Doc(therapy_type="T2"))
        for reference in (None, "Therapy Plan"):
            row = self.row(item_code="PKG1", reference_dt=reference, reference_dn="PL1" if reference else None)
            with self.subTest(reference=reference), self.assertRaisesRegex(ValidationError, "多项目套餐"):
                self.guards.validate_sales_invoice(self.invoice(row))

    def test_service_request_therapy_cannot_bypass_binding_with_substitute_item(self):
        self.frappe.add("Service Request", name="SR1", patient="P1", company="C1", template_dt="Therapy Type", template_dn="T1", docstatus=1)
        for item in ("I1", "OFFICE"):
            with self.subTest(item=item), self.assertRaisesRegex(ValidationError, "尚未关联"):
                self.guards.validate_sales_invoice(self.invoice(self.row(item_code=item, reference_dt="Service Request", reference_dn="SR1")))

    def test_appointment_therapy_uses_plan_binding(self):
        self.frappe.add("Patient Appointment", name="A1", patient="P1", company="C1", therapy_type="T1", therapy_plan="PL1")
        row = self.row(rehab_order=None, reference_dt="Patient Appointment", reference_dn="A1")
        self.guards.validate_sales_invoice(self.invoice(row))
        self.assertEqual(row.rehab_order, "O1")

    def test_non_positive_or_non_finite_charge_quantity_is_blocked(self):
        for qty in (0, -1, "NaN", "Infinity"):
            with self.subTest(qty=qty), self.assertRaises(ValidationError):
                self.guards.validate_sales_invoice(self.invoice(self.row(qty=qty)))

    def test_refund_requires_original_submitted_positive_invoice_and_row(self):
        for change in ({"return_against": None}, {"return_against": "MISSING"}):
            invoice = self.refund()
            invoice.update(change)
            with self.subTest(change=change), self.assertRaises(ValidationError):
                self.guards.validate_sales_invoice(invoice)
        for change in ({"docstatus": 0}, {"docstatus": 2}, {"is_return": 1}):
            invoice = self.refund()
            self.frappe.records["Sales Invoice", "ORIGINAL"].update(change)
            with self.subTest(change=change), self.assertRaises(ValidationError):
                self.guards.validate_sales_invoice(invoice)

    def test_valid_refund_preserves_authorization_and_cannot_escape_ca(self):
        invoice = self.refund(rehab_order=None)
        self.guards.validate_sales_invoice(invoice)
        self.assertEqual(invoice["items"][0].rehab_order, "O1")
        self.assertEqual(len(self.frappe.authorization_calls), 2)
        self.frappe.ca_configured = False
        with self.assertRaises(ValidationError):
            self.guards.validate_sales_invoice(invoice)

    def test_refund_identity_and_original_line_substitution_is_rejected(self):
        for changes in ({"rehab_order": "OTHER"}, {"sales_invoice_item": "OTHER"}, {"reference_dt": "Therapy Type", "reference_dn": "T1"}):
            invoice = self.refund()
            invoice["items"][0].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                self.guards.validate_sales_invoice(invoice)
        for field, value in (("patient", "P2"), ("company", "C2"), ("customer", "CUSTOMER2")):
            invoice = self.refund()
            invoice[field] = value
            with self.subTest(field=field), self.assertRaises(ValidationError):
                self.guards.validate_sales_invoice(invoice)

    def test_refund_cannot_strip_all_therapy_markers(self):
        invoice = self.refund(item_code="OFFICE", rehab_order=None)
        with self.assertRaisesRegex(ValidationError, "不能移除"):
            self.guards.validate_sales_invoice(invoice)

    def test_refund_quantity_cannot_be_positive_or_excessive(self):
        for qty in (0, 1, -3):
            invoice = self.refund()
            invoice["items"][0].qty = qty
            with self.subTest(qty=qty), self.assertRaises(ValidationError):
                self.guards.validate_sales_invoice(invoice)

    def test_unrelated_refund_stays_unaffected(self):
        original_row = self.row(name="ORIGINAL-ROW", item_code="OFFICE", rehab_order=None)
        self.frappe.add("Sales Invoice", name="ORIGINAL", docstatus=1, **self.invoice(original_row, patient=None))
        row = self.row(item_code="OFFICE", rehab_order=None, qty=-1, sales_invoice_item="ORIGINAL-ROW")
        self.guards.validate_sales_invoice(self.invoice(row, patient=None, is_return=1, return_against="ORIGINAL"))
        self.assertEqual(self.frappe.authorization_calls, [])


if __name__ == "__main__":
    unittest.main()
