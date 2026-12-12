"""Run on an isolated site provisioned with the six Rehab roles and console menu."""

import unittest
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

    def test_joint_job_does_not_open_unrelated_clinical_queues(self):
        self.account(THERAPIST, BOOKING)
        for method in ("therapist_console.options", "booking_console.pending_orders"):
            self.assertIsNotNone(rpc(method))
        for method in ("doctor_workstation.get_options", "execution_charging.get_queue"):
            with self.assertRaises(frappe.PermissionError):
                rpc(method)
