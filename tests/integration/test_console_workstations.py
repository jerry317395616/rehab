"""Run on an isolated site provisioned with the six Rehab roles and console menu."""

import unittest
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.handler import execute_cmd
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from rehab import frontend_auth
from rehab.role_catalog import BILLING, BOOKING, JOBS, LEAD, PHYSICIAN, THERAPIST


READS = {
    "intake": ["patient_registration_console.get_options", "patient_visit_console.get_options",
               "patient_visit_console.get_visits"],
    "doctor": ["doctor_workstation.get_options", "doctor_workstation.get_patient_choices"],
    "assess": ["assessment_workbench_api.get_tasks"],
    "roster": ["roster_console.get_options", "roster_console.get_plans", "roster_detail_console.get_options"],
    "dispatch": ["dispatch_console.get_options", "dispatch_console.get_orders"],
    "calendar": ["booking_console.options", "booking_console.day"],
    "book": ["booking_console.pending_orders"],
    "execute": ["therapist_console.options", "therapist_console.queue"],
    "collect": ["execution_charging.get_queue"],
    "invoices": ["execution_charging.get_queue"],
}
ADMIN = "康复系统管理员"
EXPECTED = {
    ADMIN: {"intake", "doctor", "roster", "dispatch", "calendar", "book", "collect", "invoices"},
    LEAD: {"roster", "dispatch", "calendar"},
    PHYSICIAN: {"intake", "doctor"},
    BOOKING: {"intake", "calendar", "book"},
    THERAPIST: {"assess", "execute"},
    BILLING: {"collect", "invoices"},
}
LANDING = {
    LEAD: {"Rehab Team Dispatch Item"}, PHYSICIAN: {"Rehab Doctor Workstation"},
    BOOKING: {"Rehab Patient Visits", "Patient Encounter"},
    THERAPIST: {"rehab-treatment-workstation"}, BILLING: {"Sales Invoice"},
}


def rpc(endpoint, **args):
    name = "rehab." + endpoint
    target = frappe.get_attr(name)
    assert "GET" in frappe.allowed_http_methods_for_whitelisted_func.get(target, ())
    request = Request(EnvironBuilder(path="/api/method/" + name, method="GET", query_string=args).get_environ())
    with patch.object(frappe.local, "request", request, create=True), \
            patch.object(frappe.local, "form_dict", frappe._dict(args), create=True), \
            patch.object(frontend_auth, "get_csrf_token", lambda: "isolated-test"):
        return execute_cmd(name)


def post(method, **payload):
    name = "rehab." + method
    request = Request(EnvironBuilder(path="/api/method/" + name, method="POST").get_environ())
    with (
        patch.object(frappe.local, "request", request, create=True),
        patch.object(frappe.local, "form_dict", frappe._dict(data=payload), create=True),
    ):
        return execute_cmd(name)


class WorkstationTests(unittest.TestCase):
    def setUp(self):
        if not (frappe.local.site.startswith("test_") and frappe.conf.mute_emails and frappe.conf.pause_scheduler):
            self.fail("Requires a test site with mail and scheduling disabled")
        self.original_user = frappe.session.user
        frappe.set_user("Administrator")
        frappe.db.savepoint("workstation_roles")
        self.addCleanup(self.restore)

    def restore(self):
        frappe.db.rollback(save_point="workstation_roles")
        frappe.set_user(self.original_user)

    def account(self, *jobs, company=None):
        frappe.set_user("Administrator")
        user = frappe.get_doc(dict(
            doctype="User", email=uuid4().hex + "@example.invalid", first_name="岗位验收",
            user_type="System User", send_welcome_email=0, roles=[dict(role=job) for job in jobs],
        )).insert().name
        if company:
            frappe.get_doc(dict(doctype="User Permission", user=user, allow="Company",
                                for_value=company, apply_to_all_doctypes=1)).insert()
        frappe.set_user(user)
        self.assertSetEqual(set(frappe.get_roles()).intersection(JOBS), set(jobs))

    def test_six_job_landing_and_queue_boundaries(self):
        self.assertEqual(set(EXPECTED), set(JOBS))
        company = frappe.db.get_value("Company", {}, "name")
        self.assertTrue(company, "Provide a synthetic test company")
        for job, allowed in EXPECTED.items():
            with self.subTest(job=job):
                self.account(job, company=company if job == BILLING else None)
                session = rpc("frontend_auth.get_session")
                self.assertEqual(session["rehab_home"], job != ADMIN)
                self.assertEqual(session["physician_home"], job == PHYSICIAN)
                app = rpc("personnel_directory.get_console_application")
                module = next(m for m in app["modules"] if m["name"] == "Rehab")
                if job in LANDING:
                    targets = {item["id"]: item["target"]["name"] for item in module["items"]}
                    self.assertIn(targets[module["default_item_id"]], LANDING[job])
                for area, endpoints in READS.items():
                    for endpoint in endpoints:
                        args = {
                            "therapist_console.queue": dict(date=frappe.utils.nowdate(), scope="mine"),
                            "assessment_workbench_api.get_tasks": dict(patient=""),
                            "execution_charging.get_queue": dict(view="Billed" if area == "invoices" else "Pending"),
                        }.get(endpoint, {})
                        with self.subTest(endpoint=endpoint, args=args):
                            if area in allowed:
                                self.assertIsNotNone(rpc(endpoint, **args))
                            else:
                                with self.assertRaises(frappe.PermissionError):
                                    rpc(endpoint, **args)

    def test_cashier_requires_an_institution(self):
        self.account(BILLING)
        with self.assertRaises(frappe.PermissionError):
            rpc("execution_charging.get_queue")

    def test_cashier_cycle_with_individual_refund_authorization(self):
        # Never let the invoice, payments or temporary authorization survive this test.
        with patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit")):
            self._check_cashier_cycle()

    def _check_cashier_cycle(self):
        queue = rpc("execution_charging.get_queue")["data"]
        source = next((row for row in queue if row["can_review"]), None)
        if not source:
            self.skipTest("Provide a completed, billable synthetic session with valid pricing")
        self.account(BILLING, company=source["company"])
        session = source["name"]
        items = rpc("execution_charging.get_queue", keyword=session)["data"]
        self.assertTrue(any(row["name"] == session and row["can_review"] for row in items))
        lines = rpc("charge_billing.get_session_lines", session=session)["lines"]
        prices = rpc("charge_price_api.search_price_options", field="price_list")
        self.assertTrue(lines and prices)
        choices = {r["key"]: r["default_qty"] for r in lines if r["requirement"] == "Required"}
        args = dict(session=session, execution_queue=True, selections=choices)
        for price in prices:
            args["price_list"] = price["value"]
            try:
                preview = post("charge_billing.preview_session", **args)
                break
            except frappe.ValidationError as exc:
                if "缺少唯一有效价格" not in str(exc):
                    raise
        else:
            self.fail("Test fixture needs a valid selling price")
        args.update(request_id=uuid4().hex, confirmation=preview["confirmation"])
        result = post("charge_billing.create_session_invoice", **args)
        self.assertEqual(result, post("charge_billing.create_session_invoice", **args))
        name = result["name"]

        def detail():
            return rpc("execution_settlement.detail", name=name, session=session)

        def check(state):
            rows = rpc("execution_charging.get_queue", view="Billed", keyword=name, settlement=state)["data"]
            self.assertEqual([(r["name"], r.get("settlement")) for r in rows], [(session, state)])

        def apply(action, detail, **values):
            args = dict(
                name=name,
                session=session,
                action=action,
                version=detail["invoice"]["version"],
                request_id=uuid4().hex,
                **values,
            )
            result = post("execution_settlement.command", **args)
            self.assertEqual(result, post("execution_settlement.command", **args))
            return result

        check("Draft")
        draft = detail()
        self.assertIn("submit", draft["actions"])
        apply("submit", draft)
        check("Unpaid")
        invoice = detail()
        self.assertIn("receive", invoice["actions"])
        self.assertNotIn("credit", invoice["actions"])
        self.assertTrue(invoice["modes"])
        apply(
            "receive",
            invoice,
            amount=invoice["invoice"]["outstanding"],
            mode=invoice["modes"][0]["value"],
            payment_date=invoice["today"],
            reference="QA-" + uuid4().hex,
        )
        with self.assertRaises(frappe.TimestampMismatchError):
            post(
                "execution_settlement.command",
                name=name,
                session=session,
                action="receive",
                version=invoice["invoice"]["version"],
                request_id=uuid4().hex,
            )
        check("Settled")
        paid = detail()
        self.assertNotIn("refund", paid["actions"])
        with self.assertRaises(frappe.PermissionError):
            post(
                "execution_settlement.command",
                name=name,
                session=session,
                action="credit",
                version=paid["invoice"]["version"],
                request_id=uuid4().hex,
            )

        actor = frappe.session.user
        frappe.set_user("Administrator")
        grant = frappe.get_doc(
            dict(
                doctype="Rehab Individual Authorization",
                account=actor,
                function_key="Rehab Refund Reviewer",
                enabled=1,
                reason="隔离站自动核对退费授权",
            )
        ).insert()
        frappe.set_user(actor)
        current = detail()
        self.assertIn("credit", current["actions"])
        quantities = {r["name"]: r["available_return_qty"] for r in current["items"]}
        quote = post(
            "execution_settlement.preview_credit",
            name=name,
            session=session,
            version=current["invoice"]["version"],
            quantities=quantities,
        )
        grant.enabled = 0
        frappe.set_user("Administrator")
        grant.save()
        frappe.set_user(actor)
        with self.assertRaises(frappe.PermissionError):
            post(
                "execution_settlement.command",
                name=name,
                session=session,
                action="credit",
                version=current["invoice"]["version"],
                request_id=uuid4().hex,
                reason="撤权后确认应被拒绝",
                quantities=quantities,
                confirmation=quote["confirmation"],
            )
        frappe.set_user("Administrator")
        grant.enabled = 1
        grant.save()
        frappe.set_user(actor)
        apply(
            "credit",
            current,
            reason="隔离站退费测试",
            quantities=quantities,
            confirmation=quote["confirmation"],
        )
        check("RefundDue")
        credit = detail()
        self.assertIn("refund", credit["actions"])
        self.assertEqual(len(credit["refund_sources"]), 1)
        voucher = credit["refund_sources"][0]
        apply(
            "refund",
            credit,
            reason="隔离站退款测试",
            amount=voucher["maximum"],
            credit_note=voucher["value"],
            mode=credit["modes"][0]["value"],
            payment_date=credit["today"],
            reference="QA-" + uuid4().hex,
        )
        complete = detail()
        self.assertEqual(len(complete["payments"]), 2)
        self.assertEqual(len(complete["credits"]), 1)
        self.assertEqual(Decimal(complete["invoice"]["refunded"]), Decimal(paid["invoice"]["received"]))
        self.assertNotIn("refund", complete["actions"])
        frappe.set_user("Administrator")
        grant.enabled = 0
        grant.save()
        frappe.set_user(actor)
        self.assertNotIn("credit", detail()["actions"])
        frappe.set_user("Administrator")
        other = frappe.db.get_value("Company", {"name": ["!=", source["company"]]}, "name")
        if other:
            self.account(BILLING, company=other)
            self.assertFalse(rpc("execution_charging.get_queue", view="Billed", keyword=name)["data"])
            with self.assertRaises(frappe.PermissionError):
                detail()

    def test_joint_job_does_not_open_unrelated_clinical_queues(self):
        self.account(THERAPIST, BOOKING)
        for method in ("therapist_console.options", "booking_console.pending_orders"):
            self.assertIsNotNone(rpc(method))
        for method in ("doctor_workstation.get_options", "execution_charging.get_queue"):
            with self.assertRaises(frappe.PermissionError):
                rpc(method)
