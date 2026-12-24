"""Run on an isolated site provisioned with the six Rehab roles and console menu."""

import json
import unittest
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.handler import execute_cmd
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from rehab import frontend_auth
from rehab.clinical_job_scope import MARKER
from rehab.system_admin_bootstrap import done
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
    return post_fields(method, data=payload)


def post_fields(method, **fields):
    name = "rehab." + method
    request = Request(EnvironBuilder(path="/api/method/" + name, method="POST").get_environ())
    with (
        patch.object(frappe.local, "request", request, create=True),
        patch.object(frappe.local, "form_dict", frappe._dict(fields), create=True),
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
        summary = rpc("workstation_summary.get_summary")
        self.assertTrue(summary["cards"])
        self.assertTrue(all(r["state"] == "restricted" and r["count"] is None for r in summary["cards"]))
        self.assertTrue(any(not r["ready"] for r in summary["checks"]))

    def _operations_grant(self):
        actor = frappe.session.user
        frappe.set_user("Administrator")
        grant = frappe.get_doc(dict(
            doctype="Rehab Individual Authorization", account=actor, function_key="Rehab Operations Analyst",
            enabled=1, reason="隔离站核对运营统计范围",
        )).insert()
        frappe.set_user(actor)
        return grant

    def test_operations_require_individual_grant(self):
        company = frappe.db.get_value("Company", {}, "name")
        self.assertTrue(company)
        self.account(ADMIN, company=company)
        actor = frappe.session.user

        def denied():
            self.assertFalse(rpc("workstation_summary.get_summary")["can_view_operations"])
            with self.assertRaises(frappe.PermissionError):
                rpc("workstation_summary.operations_options")
            with self.assertRaises(frappe.PermissionError):
                rpc("workstation_summary.get_operations", company=company)
            with self.assertRaises(frappe.PermissionError):
                rpc("department_quality.get_board", company=company, department="Outside")

        denied()
        grant = self._operations_grant()
        self.assertTrue(rpc("workstation_summary.get_summary")["can_view_operations"])
        options = rpc("workstation_summary.operations_options")
        self.assertEqual(options["companies"], [company])
        self.assertTrue(options["can_review_department"])
        with self.assertRaises(frappe.PermissionError):
            rpc("department_quality.get_board", company="Outside", department="Outside")
        with self.assertRaises(frappe.ValidationError):
            rpc("department_quality.get_board", company=company, department="")
        with self.assertRaises(frappe.PermissionError):
            rpc("workstation_summary.get_operations", company="Outside-" + uuid4().hex)
        with self.assertRaises(frappe.ValidationError):
            rpc("workstation_summary.get_operations", company=company, days="31")
        frappe.set_user("Administrator")
        grant.enabled = 0
        grant.save()
        frappe.set_user(actor)
        denied()

    def _counts(self):
        from rehab.execution_charge_scope import companies

        summary = rpc("workstation_summary.get_summary")
        self.assertEqual(companies(), ())
        self.assertEqual(frappe.local.response_headers["Cache-Control"], "private, no-store")
        result = {}
        for card in summary["cards"]:
            self.assertEqual(set(card), {"key", "item_id", "state", "count"})
            self.assertNotIn(card["key"], result)
            result[card["key"]] = card["count"]
        return result

    def test_overview_navigation_and_counts_follow_the_operator(self):
        fees = {"pending", "Draft", "Unpaid", "PartlyPaid"}
        therapy = {"tasks", "Review", "assess"}
        intake = {"visits", "booking"}
        dispatch = {"dispatch", "returned", "plans"}
        company = frappe.db.get_value("Company", {}, "name")
        for roles, keys in [
            ((BILLING,), fees), ((ADMIN,), fees | intake | dispatch), ((LEAD,), dispatch),
            ((PHYSICIAN,), {"myVisits"}), ((THERAPIST,), therapy), ((BOOKING,), intake),
            ((THERAPIST, BOOKING), therapy | intake),
        ]:
            with self.subTest(roles=roles):
                self.account(*roles, company=company if BILLING in roles else None)
                counts = self._counts()
                self.assertEqual(set(counts), keys)
                menu = rpc("personnel_directory.get_console_application")
                allowed = {i["id"] for m in menu["modules"] if m["name"] == "Rehab" for i in m["items"]}
                summary = rpc("workstation_summary.get_summary")
                self.assertTrue(all(c["item_id"] in allowed for c in summary["cards"]))
                if PHYSICIAN in roles:
                    # No practitioner is attached to this temporary user.
                    self.assertIsNone(counts["myVisits"])
                    self.assertFalse(summary["checks"][0]["ready"])
                elif LEAD in roles:
                    self.assertTrue(all(n is None for n in counts.values()))
                    self.assertTrue(all(c["state"] == "restricted" for c in summary["cards"]))
                    self.assertTrue(rpc("dispatch_console.get_options")["scope_notice"])
                    self.assertEqual(rpc("dispatch_console.get_orders")["total"], 0)
                    self.assertTrue(rpc("booking_console.options")["scope_notice"])
                    self.assertEqual(rpc("booking_console.day")["records"], [])
                else:
                    self.assertTrue(all(isinstance(n, int) for n in counts.values()))
                if BILLING in roles:
                    for key in fees:
                        filters = {} if key == "pending" else {"view": "Billed", "settlement": key}
                        self.assertEqual(counts[key], rpc("execution_charging.get_queue", **filters)["total"])

    def test_department_profile_cannot_be_replaced_by_directory_permissions(self):
        from rehab import charge_access, medical_staff

        self.account(LEAD, BOOKING)
        self.assertTrue(rpc("dispatch_console.get_options")["scope_notice"])
        booking = rpc("booking_console.options")
        self.assertTrue(booking["can_book"])
        self.assertFalse(booking["scope_notice"])
        self.assertIsNone(self._counts()["dispatch"])
        self.assertIsInstance(self._counts()["booking"], int)
        self.account(LEAD, PHYSICIAN)
        self.assertFalse(rpc("booking_console.options")["can_book"])
        with self.assertRaises(frappe.PermissionError):
            rpc("booking_console.pending_orders")
        with patch.object(charge_access, "can", return_value=True):
            self.assertEqual(medical_staff.department_lead_scope(), ())
        self.account(LEAD, ADMIN)
        self.assertIsNone(medical_staff.department_lead_scope())
        self.assertFalse(rpc("dispatch_console.get_options")["scope_notice"])

    def test_cashier_cycle_with_individual_refund_authorization(self):
        # Never let the invoice, payments or temporary authorization survive this test.
        with patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit")):
            self._check_cashier_cycle()

    def test_billing_contention_and_retry(self):
        """Hold a real uncommitted invoice, then retry from a second MariaDB session."""
        from concurrent.futures import ThreadPoolExecutor
        from contextvars import Context
        from pathlib import Path
        from threading import Event
        from queue import Queue
        from frappe.exceptions import QueryTimeoutError

        if frappe.conf.db_type != "mariadb":
            self.skipTest("Requires MariaDB lock wait timeouts")
        site = frappe.local.site
        sites_path = str(Path(frappe.local.sites_path).resolve())
        database = frappe.conf.db_name
        primary = frappe.db.sql("select connection_id()")[0][0]
        source = next((row for row in rpc("execution_charging.get_queue")["data"] if row["can_review"]), None)
        if not source:
            self.skipTest("Requires an already committed, synthetic billable session")
        session = source["name"]
        ready, release = Queue(), Event()

        def hold_invoice():
            frappe.init(site, sites_path=sites_path)
            try:
                self.assertTrue(site.startswith("test_") and frappe.conf.pause_scheduler and frappe.conf.mute_emails)
                self.assertEqual(frappe.conf.db_name, database)
                frappe.connect()
                self.assertNotEqual(frappe.db.sql("select connection_id()")[0][0], primary)
                frappe.set_user("Administrator")
                frappe.db.sql("set session innodb_lock_wait_timeout=3")
                with patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit")):
                    params = self._draft_args(session)
                    created = post("charge_billing.create_session_invoice", **params)
                    ready.put((params, created))
                    self.assertTrue(release.wait(30), "Second connection failed to finish")
            except Exception as exc:
                ready.put(exc)
                raise
            finally:
                if frappe.db:
                    frappe.db.rollback()
                frappe.destroy()

        with patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit")):
            self.account(BILLING, company=source["company"])
            timeout = int(frappe.db.sql("select @@session.innodb_lock_wait_timeout")[0][0])
            with ThreadPoolExecutor(max_workers=1) as pool:
                first = pool.submit(Context().run, hold_invoice)
                try:
                    response = ready.get(timeout=45)
                    if isinstance(response, Exception):
                        raise response
                    params, uncommitted = response
                    self.assertFalse(frappe.db.exists("Sales Invoice", uncommitted["name"]))
                    retry = dict(params, request_id=uuid4().hex)
                    frappe.db.sql("set session innodb_lock_wait_timeout=1")
                    self.assertEqual(rpc("execution_charging.get_queue", keyword=session)["total"], 1)
                    with self.assertRaises(QueryTimeoutError):
                        post("charge_billing.create_session_invoice", **retry)
                finally:
                    release.set()
                    frappe.db.sql(f"set session innodb_lock_wait_timeout={timeout}")
                    first.result(timeout=15)
            result = post("charge_billing.create_session_invoice", **retry)
            self.assertEqual(result, post("charge_billing.create_session_invoice", **retry))
            rows = rpc("execution_charging.get_queue", view="Billed", keyword=session, settlement="Draft")
            self.assertEqual([row["name"] for row in rows["data"]], [session])

    def _draft_args(self, session):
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
        return args

    def _verify_course_session(self, patient, key, episode, order, session):
        """Cross-check the actual persisted source links, not just queue counts."""
        encounter_field = "inpatient_record" if key.startswith("ip:") else "patient_encounter"
        self.assertEqual(
            frappe.db.get_value(
                "Rehab Patient Episode", episode, ["patient", "encounter_key", "status"]
            ),
            (patient, key, "Closed"),
        )
        self.assertEqual(
            frappe.db.get_value("Rehab Order", order, ["patient", encounter_field]),
            (patient, key[3:]),
        )
        self.assertTrue(
            frappe.db.exists(
                "Rehab Patient Episode Link",
                dict(episode=episode, source_name=order, section="orders", status="Active"),
            )
        )
        doc = frappe.db.get_value(
            "Therapy Session",
            session,
            ["patient", "rehab_order", "rehab_treatment_task", "docstatus"],
            as_dict=True,
        )
        self.assertEqual((doc.patient, doc.rehab_order, doc.docstatus), (patient, order, 1))
        self.assertEqual(
            frappe.db.get_value(
                "Rehab Treatment Task",
                doc.rehab_treatment_task,
                ["patient", "rehab_order", "therapy_session", "status"],
            ),
            (patient, order, session, "Completed"),
        )

    def _check_cashier_cycle(self, only_session=None):
        queue = rpc("execution_charging.get_queue", keyword=only_session or "")["data"]
        source = next((row for row in queue if row["can_review"]
                       and (not only_session or row["name"] == only_session)), None)
        if only_session:
            self.assertIsNotNone(source, "The same completed session must be billable")
        if not source:
            self.skipTest("Provide a completed, billable synthetic session with valid pricing")
        self.account(BILLING, company=source["company"])
        before = self._counts() if only_session else {}
        session = source["name"]
        items = rpc("execution_charging.get_queue", keyword=session)["data"]
        self.assertTrue(any(row["name"] == session and row["can_review"] for row in items))
        args = self._draft_args(session)
        result = post("charge_billing.create_session_invoice", **args)
        self.assertEqual(result, post("charge_billing.create_session_invoice", **args))
        name = result["name"]

        def detail():
            return rpc("execution_settlement.detail", name=name, session=session)

        def check(state):
            rows = rpc("execution_charging.get_queue", view="Billed", keyword=name, settlement=state)["data"]
            self.assertEqual([(r["name"], r.get("settlement")) for r in rows], [(session, state)])
            if only_session:
                from rehab.department_flow import _billing
                actor = frappe.session.user
                frappe.set_user("Administrator")
                try:
                    task = frappe.db.get_value("Therapy Session", session, "rehab_treatment_task")
                    department = frappe.db.get_value("Rehab Treatment Task", task, "department")
                    day = str(frappe.db.get_value("Therapy Session", session, "start_date"))
                    results = [s for ref, _, s in _billing(source["company"], department, day, day) if ref == session]
                    self.assertEqual(results, [{"Draft":"draft", "Unpaid":"unpaid", "Settled":"settled",
                                                "RefundDue":"adjustment"}[state]])
                finally:
                    frappe.set_user(actor)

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
        if only_session:
            self.assertEqual(self._counts(), {**before, "pending": before["pending"] - 1, "Draft": before["Draft"] + 1})
        draft = detail()
        self.assertIn("submit", draft["actions"])
        apply("submit", draft)
        check("Unpaid")
        if only_session:
            self.assertEqual(self._counts(), {**before, "pending": before["pending"] - 1, "Unpaid": before["Unpaid"] + 1})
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
        if only_session:
            self.assertEqual(self._counts(), {**before, "pending": before["pending"] - 1})
        paid = detail()
        if only_session:
            from rehab import role_scope as scoped
            order=frappe.db.get_value("Therapy Session", session,"rehab_order")
            dept=frappe.db.get_value("Rehab Order",order,"clinical_department")
            for org,unit,visible in ((source["company"],dept,True),("OTHER",dept,False),(source["company"],"OTHER",False)):
                with patch.object(scoped,"limits_for",return_value=[dict(company=org,departments=[unit])]):
                    rows=rpc("execution_charging.get_queue",view="Billed",keyword=name)["data"]
                    self.assertEqual(bool(rows),visible)
                    if visible:self.assertEqual(detail()["invoice"]["version"],paid["invoice"]["version"])
                    else:
                        with self.assertRaises(frappe.PermissionError):detail()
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
                grant_company=source["company"],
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
        check("Settled")
        if only_session:
            originals = frappe.db.sql(
                """select distinct i.parent from `tabSales Invoice Item` i
                   join `tabSales Invoice` p on p.name=i.parent
                   where i.reference_dt='Therapy Session' and i.reference_dn=%s
                   and p.docstatus=1 and not p.is_return""",
                (session,),
                pluck=True,
            )
            self.assertEqual(originals, [name])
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
            self.assertEqual(self._counts()["pending"], rpc("execution_charging.get_queue")["total"])
            with self.assertRaises(frappe.PermissionError):
                detail()

    def test_joint_job_does_not_open_unrelated_clinical_queues(self):
        self.account(THERAPIST, BOOKING)
        for method in ("therapist_console.options", "booking_console.pending_orders"):
            self.assertIsNotNone(rpc(method))
        for method in ("doctor_workstation.get_options", "execution_charging.get_queue"):
            with self.assertRaises(frappe.PermissionError):
                rpc(method)

    def _reception_checks(self, patient, doctor, key):
        def queue(**filters):
            return post("doctor_reception.queue", keyword=key[3:], **filters)

        result = queue()
        self.assertEqual(result["counts"]["waiting"], 1)
        row, = result["rows"]
        self.assertEqual((row["patient"], row["action"], row["visit_type"]), (patient, "start", "初诊"))
        self.assertFalse(row["started"])
        self.assertEqual(queue(page=2)["rows"], [])
        self.assertFalse(queue(view="history")["total"])
        self.assertFalse(queue(date="2000-01-01")["total"])
        with self.assertRaises(frappe.ValidationError):
            queue(date="2026-02-30")
        start = dict(key=key, patient=patient, modified=str(row["modified"]))
        with self.assertRaises(frappe.PermissionError):
            post("doctor_reception.start", **{**start, "patient":"another"})
        with self.assertRaises(frappe.TimestampMismatchError):
            post("doctor_reception.start", **{**start, "modified":"stale"})
        self.account(PHYSICIAN)
        self.assertFalse(queue(scope="authorized")["total"])
        with self.assertRaises(frappe.PermissionError):
            post("doctor_reception.start", **start)
        frappe.set_user(doctor.user_id)
        self.assertEqual(queue()["counts"]["waiting"], 1)
        self.assertEqual(rpc("patient_visit_console.get_visits", patient=patient, status="reception:waiting")["total"], 1)
        for _ in range(2):
            visit = post("doctor_reception.start", **start)
            self.assertEqual(visit["context"]["key"], key)
            self.assertEqual(visit["visit"]["row"]["docstatus"], 0)
            self.assertEqual(visit["visit"]["row"]["reception_state"], "active")
            self.assertIn(visit["allergy"]["state"], ("unknown", "recorded", "unavailable"))
        self.assertEqual(rpc("patient_visit_console.get_visits", patient=patient, status="reception:waiting")["total"], 0)
        self.assertEqual(rpc("patient_visit_console.get_visits", patient=patient, status="reception:active")["total"], 1)
        self.assertEqual(frappe.db.count("Rehab Patient Operation",
            {"action":"patient_visit_start", "actor":doctor.user_id, "target":key[3:]}), 1)
        self.assertEqual(queue(state="waiting")["total"], 0)
        row, = queue(view="current", state="active")["rows"]
        self.assertEqual(row["action"], "continue")
        self.assertTrue(row["started"])
        self.assertEqual(row["native_status"], "Open")
        history = rpc("patient_visit_console.get_detail", key=key)["history"]
        self.assertEqual([v["actor"] for v in history if v["action"] == "start"], [doctor.user_id])
        edit = rpc("patient_visit_console.get_edit_context", key=key)
        self.assertNotIn("practitioner", edit["write_fields"])
        self.assertNotIn("encounter_date", edit["write_fields"])
        from rehab.patient_visit_guard import started
        self.assertTrue(started(key[3:]))

    def test_intake_handoff(self):
        with patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit")):
            self._handoff()

    def test_intake_services(self):
        from frappe.utils import now_datetime

        label = "QA" + uuid4().hex[:10]
        sample = next(
            (row for row in rpc("execution_charging.get_queue")["data"] if row["can_review"]), None
        )
        if not sample:
            self.skipTest(
                "Provide an orderable, priced synthetic therapy project and completed session"
            )
        company = sample["company"]

        def create(doctype, **fields):
            return frappe.get_doc(dict(doctype=doctype, **fields)).insert()

        dept = create("Medical Department", department=label)
        other_dept = create("Medical Department", department=label + "Alt")
        appointment = create("Appointment Type", appointment_type=label, default_duration=20)

        def practitioner(job, kind, department=dept.name):
            self.account(job)
            account = frappe.session.user
            frappe.set_user("Administrator")
            return create(
                "Healthcare Practitioner",
                first_name=label + kind,
                status="Active",
                rehab_staff_kind=kind,
                rehab_staff_company=company,
                user_id=account,
                department=department,
                enable_free_follow_ups=0,
            )

        doctor = practitioner(PHYSICIAN, "Doctor")
        nurse = practitioner(BOOKING, "Nurse")
        frappe.set_user(nurse.user_id)

        from rehab import intake_hub as hub

        context = dict(company=company, department=dept.name)
        profile = dict(first_name=label + "Tester", sex="Female", dob="1990-05-04")

        def grant(kind, **args):
            return post("intake_pass.issue", kind=kind, **context, **args)["token"]

        def scan(code, action="open", **args):
            user = frappe.session.user
            try:
                frappe.set_user("Guest")
                return post("intake_pass.portal", token=code, action=action, **args)
            finally:
                frappe.set_user(user)

        def pending():
            return post("intake_hub.inbox", **context)["rows"]

        def accept(row):
            return dict(
                name=row["name"],
                stamp=row["stamp"],
                action="accept",
                confirm=True,
                reason="现场核对",
                practitioner=doctor.name,
                appointment_type=appointment.name,
                visit_type="初诊",
            )

        self.assertTrue(rpc("patient_visit_console.get_options")["can_intake_services"])
        with self.assertRaises(frappe.PermissionError):
            post("intake_hub.inbox", company=company, department=other_dept.name)
        with self.assertRaises(frappe.PermissionError):
            post("intake_hub.exchange", action="status", registration_id=label)
        first = grant("register")
        code = grant("register")
        with self.assertRaises(frappe.PermissionError):
            scan(first)
        self.assertEqual(scan(code)["kind"], "register")
        with self.assertRaises(frappe.PermissionError):
            scan(code, "arrive", confirm=True)
        receipt = scan(code, "register", confirm=True, profile=profile)
        with self.assertRaises(frappe.PermissionError):
            scan(code, "register", confirm=True, profile=profile)
        (row,) = pending()
        self.assertEqual(receipt["number"], row["code"])
        with self.assertRaises(frappe.PermissionError):
            scan(code)
        self.assertNotIn(
            profile["first_name"], frappe.db.get_value(hub.R.OP, row["name"], "extra_json")
        )
        detail = post("intake_hub.inspect", name=row["name"])
        self.assertIn(
            doctor.name, [d["value"] for d in post("intake_hub.doctors", name=row["name"])]
        )
        data = accept(dict(**detail, name=row["name"]))
        with self.assertRaises(frappe.ValidationError):
            post("intake_hub.resolve", **dict(data, confirm=False))
        key = post("intake_hub.resolve", **data)["key"]
        self.assertEqual(post("intake_hub.resolve", **data)["key"], key)
        self.assertFalse(pending())
        record = post("outpatient_queue.board", keyword=key[3:])["rows"][0]
        arrival = grant("arrive", key=key, modified=record["modified"])
        with self.assertRaises(frappe.PermissionError):
            scan(arrival, "arrive", name="wrong", confirm=True)
        ticket = scan(arrival, "arrive", name=profile["first_name"], confirm=True)["ticket"]
        with self.assertRaises(frappe.PermissionError):
            scan(arrival, "arrive", name=profile["first_name"], confirm=True)
        screen = grant("screen")
        self.assertFalse(scan(screen)["tickets"])

        def queue(action):
            now = post("outpatient_queue.board", keyword=key[3:])["rows"][0]
            post(
                "outpatient_queue.change",
                key=key,
                modified=now["modified"],
                version=now["flow"]["version"],
                patient=record["patient"],
                request_id=uuid4().hex,
                action=action,
                reason="隔离验收",
            )

        queue("call")
        response = scan(screen)
        self.assertEqual(response["tickets"][0]["number"], ticket)
        self.assertNotIn(profile["first_name"], str(response))
        self.assertNotIn(record["patient"], str(response))
        queue("miss")
        self.assertFalse(scan(screen)["tickets"])
        post("intake_pass.issue", kind="screen", revoke=True, **context)
        with self.assertRaises(frappe.PermissionError):
            scan(screen)
        frappe.set_user(doctor.user_id)
        with self.assertRaises(frappe.PermissionError):
            grant("register")
        frappe.set_user(nurse.user_id)
        config = {
            nurse.user_id: dict(enabled=1, source="QA", company=company, departments=[dept.name])
        }
        with patch.dict(frappe.conf, rehab_intake_his=config):
            registration = dict(
                action="register",
                registration_id=label,
                mpi_id=label + "patient",
                department=dept.name,
                profile=dict(profile, first_name=label + "HIS"),
                practitioner=doctor.name,
                appointment_type=appointment.name,
                visit_type="初诊",
                date=str(now_datetime().date()),
            )

            def exchange(**args):
                return post("intake_hub.exchange", **dict(registration, **args))["status"]

            self.assertEqual(exchange(), "pending")
            self.assertEqual(exchange(), "pending")
            with self.assertRaises(frappe.ValidationError):
                exchange(mpi_id="different")
            with self.assertRaises(frappe.PermissionError):
                exchange(registration_id=label + "other", department=other_dept.name)
            (his,) = pending()
            info = post("intake_hub.inspect", name=his["name"])
            self.assertFalse(info["known"])
            entry = post("intake_hub.resolve", **accept(dict(**info, name=his["name"])))
            self.assertEqual(exchange(action="status"), "accepted")
            self.assertEqual(exchange(action="cancel"), "accepted")
            self.assertEqual(exchange(registration_id=label + "repeat"), "pending")
            (again,) = pending()
            index = post("intake_hub.inspect", name=again["name"])
            self.assertTrue(index["known"])
            self.assertEqual(index["candidates"][0]["value"], hub.V.checked(entry["key"]).patient)
            bound = hub.V.checked(entry["key"])
            confirm = dict(**accept(dict(**index, name=again["name"])), patient=bound.patient)
            with self.assertRaises(frappe.ValidationError):
                post("intake_hub.resolve", **confirm)
            post(
                "outpatient_queue.change",
                key=entry["key"],
                patient=bound.patient,
                action="withdraw",
                version="",
                request_id=uuid4().hex,
                modified=str(bound.modified),
                reason="隔离核对",
            )
            next_visit = post("intake_hub.resolve", **confirm)
            self.assertEqual(hub.V.checked(next_visit["key"]).patient, bound.patient)
            self.assertNotEqual(next_visit["key"], entry["key"])
            self.assertEqual(exchange(registration_id=label + "cancel"), "pending")
            self.assertEqual(
                exchange(action="cancel", registration_id=label + "cancel"), "cancelled"
            )
            self.assertFalse(pending())
            self.assertEqual(
                exchange(registration_id=label + "conflict", profile=profile), "pending"
            )
            (conflict,) = pending()
            with self.assertRaises(frappe.ValidationError):
                post("intake_hub.inspect", name=conflict["name"])
            post(
                "intake_hub.resolve",
                action="reject",
                confirm=True,
                name=conflict["name"],
                reason="资料冲突",
            )
            self.assertEqual(
                exchange(action="status", registration_id=label + "conflict"), "rejected"
            )
            self.assertFalse(pending())

    def test_consultation_to_outpatient_followup(self):
        """Keep the referral alive while the same patient completes a separate rehab visit."""
        with patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit")):
            self._handoff(via_consult=True)

    def _refer_to_rehab(
        self, save, practitioner, source_dept, nurse, doctor, appointment, patient, company, at
    ):
        from datetime import timedelta

        referrer = practitioner(PHYSICIAN, "Doctor", source_dept.name)
        registrar = practitioner(BOOKING, "Nurse", source_dept.name)
        frappe.set_user(nurse.user_id)
        outside = rpc(
            "patient_visit_console.references",
            kind="practitioner",
            patient=patient,
            company=company,
            department=source_dept.name,
        )
        self.assertNotIn(referrer.name, {r["value"] for r in outside})
        frappe.set_user(registrar.user_id)
        earlier = max(at.replace(hour=0, minute=0, second=0), at - timedelta(minutes=10))
        visit, receipt = save(
            "patient_visit_console",
            dict(
                patient=patient,
                company=company,
                practitioner=referrer.name,
                appointment_type=appointment.name,
                encounter_date=str(earlier.date()),
                encounter_time=str(earlier.time()),
                rehab_visit_type="初诊",
                rehab_visit_reason="隔离验证原科室接诊",
            ),
        )
        key = visit["key"]
        self.assertEqual(key, receipt["key"])
        frappe.set_user(referrer.user_id)
        (row,) = post("doctor_reception.queue", keyword=key[3:])["rows"]
        post("doctor_reception.start", key=key, patient=patient, modified=row["modified"])
        opts = post(
            "consult_console.directory", key=key, patient=patient, department=doctor.department
        )
        self.assertIn(doctor.name, {d["value"] for d in opts["doctors"]})
        source = rpc("doctor_workstation.get_context", key=key)["context"]

        def counts():
            return {
                dt: frappe.db.count(dt)
                for dt in (
                    "Patient",
                    "Patient Encounter",
                    "Rehab Patient Episode",
                    "Rehab Order",
                    "Rehab Treatment Task",
                    "Therapy Session",
                    "Sales Invoice",
                    "Payment Entry",
                )
            }

        before = counts()
        application = dict(
            key=key,
            patient=patient,
            modified=source["modified"],
            request=uuid4().hex,
            department=doctor.department,
            doctor=doctor.name,
            content=dict(
                reason="康复会诊验收",
                clinical_question="合成就诊",
                contact="申请科室",
                expected_at=str(at + timedelta(minutes=30)),
            ),
        )
        ref = post("consult_console.submit", **application)["name"]
        self.assertEqual(ref, post("consult_console.submit", **application)["name"])
        frappe.set_user(doctor.user_id)

        def received():
            return post("consult_console.detail", name=ref, box="received")

        request = received()
        self.assertEqual(
            (request["key"], request["patient"], request["target_department"]),
            (key, patient, doctor.department),
        )
        self.assertEqual(request["status"], "Submitted")
        post(
            "consult_console.process",
            name=ref,
            box="received",
            modified=request["modified"],
            action="accept",
        )
        accepted = received()
        self.assertEqual(accepted["status"], "Accepted")
        feedback = dict(
            outcome="Suitable",
            assessment="隔离验收意见",
            plan="另行安排康复接诊",
            reason="",
            reassessment="",
        )
        post(
            "consult_console.process",
            name=ref,
            box="received",
            modified=accepted["modified"],
            action="feedback",
            content=feedback,
        )
        self.assertEqual(received()["status"], "Feedback")
        with self.assertRaises(frappe.PermissionError):
            rpc("doctor_workstation.get_context", key=key)
        frappe.set_user(referrer.user_id)
        sent = post("consult_console.detail", name=ref, box="sent")
        self.assertEqual(sent["feedback"], feedback)
        self.assertEqual(counts(), before)
        preview = post(
            "patient_visit_console.preview_complete",
            key=key,
            action="complete",
            reason="会诊意见已回传",
            modified=str(frappe.db.get_value("Patient Encounter", key[3:], "modified")),
            request_id=uuid4().hex,
        )
        self.assertFalse(preview["checks"]["blocked"])
        completed = post(
            "patient_visit_console.confirm_complete", token=preview["token"], chart_checked=True
        )
        self.assertEqual(completed["key"], key)
        frappe.set_user(nurse.user_id)
        return ref, key, referrer.user_id

    def _handoff(self, via_consult=False):
        from frappe.utils import now_datetime
        from datetime import timedelta

        label = "QA" + uuid4().hex[:10]
        sample = next((row for row in rpc("execution_charging.get_queue")["data"] if row["can_review"]), None)
        if not sample:
            self.skipTest("Provide an orderable, priced synthetic therapy project and completed session")
        company = sample["company"]

        def create(doctype, **fields):
            return frappe.get_doc(dict(doctype=doctype, **fields)).insert()

        dept = create("Medical Department", department=label)
        other_dept = create("Medical Department", department=label + "Alt")
        appointment = create("Appointment Type", appointment_type=label, default_duration=20)
        gender = frappe.db.get_value("Gender", {}, "name")

        def practitioner(job, kind, department=dept.name):
            self.account(job)
            account = frappe.session.user
            frappe.set_user("Administrator")
            return create(
                "Healthcare Practitioner",
                first_name=label + kind,
                status="Active",
                rehab_staff_kind=kind,
                rehab_staff_company=company,
                user_id=account,
                department=department,
                enable_free_follow_ups=0,
            )

        doctor = practitioner(PHYSICIAN, "Doctor")
        nurse = practitioner(BOOKING, "Nurse")
        frappe.set_user(nurse.user_id)

        def save(module, values):
            request = uuid4().hex
            args = dict(values=values, reason="隔离验收", request_id=request)
            token = post(module + ".preview_save", **args)["token"]
            result = post(module + ".confirm_save", token=token)
            receipt = rpc(module + ".get_receipt", request_id=request)
            return result, receipt

        # Simulate both native site settings only for this request. No settings are saved.
        auto_link = 0
        setting = frappe.db.get_single_value

        def with_billing(doctype, fieldname, *args, **kwargs):
            if (doctype, fieldname) == ("Healthcare Settings", "link_customer_to_patient"):
                return auto_link
            return setting(doctype, fieldname, *args, **kwargs)

        with patch.object(frappe.db, "get_single_value", with_billing):
            draft = post(
                "patient_registration_console.preview_save",
                values=dict(first_name=label, sex=gender),
                request_id=uuid4().hex,
                reason="隔离验收",
            )
            self.assertIn("收费客户", draft["billing_notice"])
            self.assertTrue(draft["can_confirm"])
            auto_link = 1
            with patch("rehab.role_scope.limits_for",return_value=[dict(company=company,departments=[dept.name])]):
                enrolled, receipt = save("patient_registration_console", dict(first_name=label, sex=gender))
                self.assertEqual(rpc("patient_registration_console.get_detail",name=enrolled["name"])["row"]["name"],enrolled["name"])
        self.assertTrue(frappe.db.get_value("Patient", enrolled["name"], "customer"))
        patient = enrolled["name"]
        self.assertEqual(receipt["name"], patient)

        choices = rpc(
            "patient_visit_console.references",
            kind="practitioner",
            patient=patient,
            company=company,
            department=dept.name,
        )

        self.assertEqual({r["value"] for r in choices}, {doctor.name})
        now = now_datetime().replace(microsecond=0)
        at = max(now.replace(hour=0, minute=0, second=0), now - timedelta(minutes=2))
        if via_consult:
            # Keep the negative-control department unrelated to either encounter.
            frappe.set_user("Administrator")
            source_dept = create("Medical Department", department=label + "Origin")
            referral, original_key, referrer = self._refer_to_rehab(
                save, practitioner, source_dept, nurse, doctor, appointment, patient, company, at
            )
        visit, receipt = save(
            "patient_visit_console",
            dict(
                patient=patient,
                company=company,
                practitioner=doctor.name,
                appointment_type=appointment.name,
                encounter_date=str(at.date()),
                encounter_time=str(at.time()),
                rehab_visit_type="初诊",
                rehab_visit_reason="隔离测试",
            ),
        )
        key = visit["key"]
        self.assertEqual(receipt["key"], key)
        self.assertTrue(key.startswith("pe:"))

        self.assertEqual(frappe.db.get_value("Patient Encounter", key[3:], "patient"), patient)
        frappe.db.savepoint("queue_actions")
        def queue_row():
            return post("outpatient_queue.board", keyword=key[3:])["rows"][0]
        def move(action,row=None,**extra):
            r=row or queue_row()
            return dict(key=key,patient=patient,modified=r["modified"],version=r["flow"].get("version",""),
                        action=action,reason="隔离核对",request_id=uuid4().hex,**extra)
        try:
            with patch.dict(frappe.conf,rehab_require_outpatient_checkin=1):
                self.assertEqual(queue_row()["reception_state"],"registered")
                frappe.set_user(doctor.user_id)
                with self.assertRaises(frappe.ValidationError):
                    post("doctor_reception.start",key=key,patient=patient,modified=visit.get("modified") or queue_row()["modified"])
                frappe.set_user(nurse.user_id)
            original=queue_row()
            arrive=move("arrive",original)
            self.assertIn("arrive",original["actions"])
            ticket=post("outpatient_queue.change",**arrive)["ticket"]
            self.assertTrue(ticket.isdigit())
            self.assertIn(key,[r["key"] for r in post("outpatient_queue.board",keyword="#"+ticket)["rows"]])
            self.assertEqual(queue_row()["flow"]["ticket"],ticket)
            self.assertTrue(post("outpatient_queue.change",**arrive)["replayed"])
            with self.assertRaises(frappe.ValidationError):
                post("outpatient_queue.change",**move("absent",original))
            for action in ("priority","tail","call","recall","miss"):
                post("outpatient_queue.change",**move(action))
            self.assertEqual(queue_row()["reception_state"],"missed")
            frappe.set_user(doctor.user_id)
            with self.assertRaises(frappe.ValidationError):
                post("doctor_reception.start",key=key,patient=patient,modified=original["modified"])
            frappe.set_user(nurse.user_id)
            post("outpatient_queue.change",**move("requeue"))
            self.assertEqual(queue_row()["reception_state"],"waiting")
            self.assertEqual(queue_row()["flow"]["ticket"],ticket)
            alternate=practitioner(PHYSICIAN,"Doctor")
            frappe.set_user(nurse.user_id)
            post("outpatient_queue.change",**move("redirect",doctor=alternate.name))
            self.assertEqual(frappe.db.get_value("Patient Encounter",key[3:],"practitioner"),alternate.name)
            self.assertEqual(queue_row()["flow"]["ticket"],ticket)
            post("outpatient_queue.change",**move("withdraw"))
            self.assertEqual(queue_row()["reception_state"],"withdrawn")
            self.assertEqual(rpc("patient_visit_console.get_visits", patient=patient,view="current")["total"],0)
        finally:
            frappe.db.rollback(save_point="queue_actions")
            frappe.set_user(nurse.user_id)
        rows = rpc("patient_visit_console.get_visits", patient=patient)["data"]
        self.assertIn(key, {r["key"] for r in rows})
        with self.assertRaises(frappe.PermissionError):
            post("doctor_reception.queue", keyword=patient)
        self.assertFalse(rows[0]["can_complete"])
        self.assertNotIn("completion_blocker", rows[0])
        with self.assertRaises(frappe.PermissionError):
            rpc("doctor_workstation.get_context", key=key)
        with self.assertRaises(frappe.PermissionError):
            rpc("doctor_library.picker", key=key, care_setting="Outpatient")
        frappe.set_user(doctor.user_id)
        choices = rpc("doctor_workstation.get_patient_choices", keyword=patient)["data"]

        self.assertIn(patient, {r["patient"] for r in choices})
        rows = rpc("doctor_workstation.get_patient_encounters", patient=patient)["data"]
        self.assertEqual([r["key"] for r in rows], [key])
        current = rpc("doctor_workstation.get_context", key=key)

        self.assertTrue(current["can_open"])
        frappe.db.savepoint("additional_scope_test")
        # Restrict an otherwise readable encounter, then check both the queue and the exact record.
        for department, expected in ((other_dept.name, False), (dept.name, True)):
            frappe.set_user("Administrator")
            version = rpc("role_policy.scope",role=PHYSICIAN)["version"]
            update = dict(role=PHYSICIAN,event="数据权限",reason="隔离验收",version=version,
                          rule=dict(mode="指定部门",company=company,departments=[department]))
            token = post("role_policy.preview", **update)["token"]
            post("role_policy.save", **update,token=token)
            scenario=rpc("role_workspace.diagnose",user=doctor.user_id,company=company,department=dept.name,relation="other")
            explanation=next(x["notes"] for x in scenario["actions"] if x["title"]=="完成接诊")
            self.assertEqual(any("所选科室超出" in m for m in explanation),not expected)
            self.assertTrue(any("他人接诊" in m for m in explanation))
            frappe.set_user(doctor.user_id)
            patients=rpc("patient_registration_console.get_patients",keyword=patient)["data"]
            self.assertEqual(patient in {p["name"] for p in patients},expected)
            if expected:
                self.assertEqual(rpc("patient_registration_console.get_detail",name=patient)["row"]["name"],patient)
            else:
                with self.assertRaises(frappe.PermissionError):
                    rpc("patient_registration_console.get_detail",name=patient)
            listing=rpc("doctor_workstation.get_patient_choices",keyword=patient)["data"]
            self.assertEqual(patient in {r["patient"] for r in listing},expected)
            if expected:
                records=rpc("doctor_workstation.get_patient_encounters",patient=patient)["data"]
                self.assertIn(key,{r["key"] for r in records})
                self.assertTrue(rpc("doctor_workstation.get_context",key=key)["can_open"])
            else:
                with self.assertRaises(frappe.PermissionError):
                    rpc("doctor_workstation.get_patient_encounters",patient=patient)
                with self.assertRaises(frappe.PermissionError):
                    rpc("doctor_workstation.get_context",key=key)
        frappe.db.rollback(save_point="additional_scope_test")
        self._reception_checks(patient, doctor, key)
        frappe.db.savepoint("clinical_consult")
        try:
            consultant = practitioner(PHYSICIAN, "Doctor",other_dept.name)
            alternate_consultant = practitioner(PHYSICIAN, "Doctor",other_dept.name)
            router = practitioner(LEAD,"Other",other_dept.name)
            unrelated = practitioner(LEAD,"Other")
            frappe.set_user(doctor.user_id)
            self.assertTrue(rpc("patient_visit_console.get_detail",key=key)["row"]["can_request_consult"])
            departments=post("consult_console.directory",key=key,patient=patient)["departments"]
            self.assertIn(dict(value=other_dept.name,label=other_dept.name),departments)
            options=post("consult_console.directory",key=key,patient=patient,department=other_dept.name)
            self.assertIn(consultant.name,{d["value"] for d in options["doctors"]})
            application=dict(key=key,patient=patient,modified=current["context"]["modified"],request=uuid4().hex,
                             doctor=consultant.name,department=other_dept.name,content=dict(reason="专科会诊",
                             clinical_question="隔离站合成测试",contact="原科室",expected_at=str(now)))
            submitted=post("consult_console.submit",**application)
            ref=submitted["name"]
            self.assertEqual(post("consult_console.submit",**application)["name"],ref)
            with self.assertRaises(frappe.ValidationError):
                post("consult_console.submit",**dict(application,request=uuid4().hex))
            def detail(box):
                return post("consult_console.detail",name=ref,box=box)
            def action(box,command,**kwargs):
                return post("consult_console.process",name=ref,box=box,modified=detail(box)["modified"],
                            action=command,reason="隔离验证",**kwargs)
            frappe.set_user(nurse.user_id)
            self.assertFalse(rpc("patient_visit_console.get_detail",key=key)["row"]["can_request_consult"])
            with self.assertRaises(frappe.PermissionError):
                detail("received")
            frappe.set_user(unrelated.user_id)
            with self.assertRaises(frappe.PermissionError):
                detail("department")
            frappe.set_user(consultant.user_id)
            action("received","return")
            frappe.set_user(doctor.user_id)
            action("sent","resubmit",content=application["content"])
            frappe.set_user(router.user_id)
            routing=detail("department")
            self.assertNotIn("patient",routing)
            self.assertNotIn("application",routing)
            self.assertIn(ref,[r["name"] for r in post("consult_console.inbox",box="department")["rows"]])
            action("department","transfer",doctor=alternate_consultant.name)
            frappe.set_user(consultant.user_id)
            with self.assertRaises(frappe.PermissionError):
                detail("received")
            frappe.set_user(alternate_consultant.user_id)
            self.assertIn(ref,[r["name"] for r in post("consult_console.inbox",box="received")["rows"]])
            self.assertEqual(detail("received")["application"]["reason"],"专科会诊")
            with self.assertRaises(frappe.PermissionError):
                rpc("doctor_workstation.get_context",key=key)
            action("received","accept")
            action("received","feedback",content=dict(outcome="Suitable",assessment="合成",plan="模拟后续方案",
                                                       reason="",reassessment=""))
            frappe.set_user(doctor.user_id)
            self.assertEqual(detail("sent")["feedback"]["assessment"],"合成")
            self.assertEqual(len(detail("sent")["events"]),6)
        finally:
            frappe.db.rollback(save_point="clinical_consult")
            frappe.set_user(doctor.user_id)
        frappe.set_user(nurse.user_id)
        scoped = rpc("patient_visit_console.get_visits", patient=patient, status="reception:active")
        self.assertEqual([r["key"] for r in scoped["data"]], [key])
        self.assertNotIn("allergy", scoped["data"][0])
        frappe.set_user(doctor.user_id)
        self.assertEqual(self._counts()["myVisits"], 1)
        self.assertEqual(current["context"]["key"], key)

        catalog = rpc(
            "doctor_workstation.references",
            key=key,
            kind="treatment_project",
            care_setting="Outpatient",
            therapy_type=sample["therapy_type"],
        )
        project = next(r for r in catalog if r["value"] == sample["therapy_type"])

        linked = rpc(
            "doctor_workstation.references",
            key=key,
            kind="linked_order_item",
            therapy_type=project["value"],
            care_setting="Outpatient",
        )

        selected = linked[0]
        library_args = dict(key=key, care_setting="Outpatient")
        library = rpc("doctor_library.picker", **library_args)
        self.assertIn(project["value"], [p["value"] for p in library["projects"]])
        self.assertEqual(rpc("doctor_library.history", **library_args), [])
        self.assertIn("bundles", rpc("doctor_library.packages", **library_args))
        fav = post("doctor_library.preference", **library_args, action="favorite", version=library["version"], project=project["value"])
        self.assertIn(project["value"], fav["favorites"])
        bundle = post("doctor_library.preference", **library_args, action="save", version=fav["version"],
                      title="验收项目组合", projects=[project["value"]])
        self.assertEqual(rpc("doctor_library.picker", **library_args)["bundles"], bundle["bundles"])
        with self.assertRaises(frappe.ValidationError):
            post("doctor_library.preference", **library_args, action="remove", version=fav["version"], id=bundle["bundles"][0]["id"])
        post("doctor_library.preference", **library_args, action="remove", version=bundle["version"], id=bundle["bundles"][0]["id"])
        day = now.date() + timedelta(days=1)
        item = dict(
            kind="Treatment",
            therapy_type=project["value"],
            order_item=selected["value"],
            order_term="Temporary",
            care_setting="Outpatient",
            sessions=1,
            start_date=str(day),
            end_date=str(day),
            notes="隔离站流程验收",
            prescription=dict(
                schema="rehab-prescription-v1",
                **project["duration_defaults"],
                period_kind="Calendar",
                period_days=1,
                period_limit=1,
                gap_minutes=0,
                weekdays=list(range(7)),
                equipment="Optional",
                risk=dict(
                    disposition="Clear",
                    assessed_at=str(at),
                    checks=[dict(key="test", label="隔离测试", result="Clear", finding="")],
                    precautions="",
                ),
            ),
        )
        source_line = dict(item)
        data = dict(
            key=key, source_modified=current["context"]["modified"], items=[item], request_id=str(uuid4())
        )
        frappe.db.savepoint("order_queue")
        try:

            def batch(second):
                draft_row = post(
                    "doctor_workstation.save_draft",
                    **dict(data, items=[item, second], request_id=str(uuid4())),
                )
                return post(
                    "doctor_workstation.preview_submit",
                    name=draft_row["name"],
                    modified=draft_row["modified"],
                )

            with self.assertRaisesRegex(frappe.ValidationError, "请核对并保留一项"):
                batch(dict(item, notes="不同目的", overlap_reason="不应自动合并"))
            interval = dict(
                item, order_term="Long Term", end_date=str(day + timedelta(days=1)), sessions=2
            )
            with self.assertRaisesRegex(frappe.ValidationError, "第 2 项"):
                batch(dict(interval, overlap_reason=" "))
            checked_batch = batch(dict(interval, overlap_reason="隔离核对两项方案"))
            self.assertEqual(checked_batch["summary"]["rows"][1]["batch_overlaps"], [1])
            self.assertFalse(
                frappe.db.exists("Rehab Order", dict(patient=patient, patient_encounter=key[3:]))
            )
            batch_id = str(uuid4())
            issued = post(
                "doctor_workstation.confirm", token=checked_batch["token"], request_id=batch_id
            )
            self.assertEqual(len({r["name"] for r in issued["results"]}), 2)
            repeated = post(
                "doctor_workstation.confirm", token=checked_batch["token"], request_id=batch_id
            )
            self.assertEqual(issued["results"], repeated["results"])
            self.assertEqual(
                frappe.db.count("Rehab Order", dict(patient=patient, patient_encounter=key[3:])), 2
            )

            original = issued["results"][1]["name"]
            old = frappe.get_doc("Rehab Order", original)
            previous_digest = old.order_digest
            args = dict(name=original, modified=str(old.modified), key=key, patient=patient)

            def prepare(mode):
                return rpc("doctor_workstation.prepare_continuation", mode=mode, **args)

            def save_change(mode, start):
                ref = dict(
                    mode=mode, source=original, modified=str(old.modified), reason="隔离核对"
                )
                line = dict(
                    interval,
                    start_date=str(start),
                    end_date=str(start + timedelta(days=2)),
                    continuation=ref,
                    overlap_reason="隔离核对另一条临时医嘱" if start == day else "",
                )
                return post(
                    "doctor_workstation.save_draft",
                    **dict(data, items=[line], request_id=str(uuid4())),
                )

            def preview_change(draft_row):
                return post(
                    "doctor_workstation.preview_submit",
                    name=draft_row["name"],
                    modified=draft_row["modified"],
                )

            with self.assertRaises(frappe.PermissionError):
                rpc(
                    "doctor_workstation.prepare_continuation",
                    mode="renew",
                    **dict(args, patient="other"),
                )
            renewed = prepare("renew")
            self.assertEqual(renewed["baseline"]["earliest"], str(day + timedelta(days=2)))
            self.assertNotIn("risk", renewed["schedule"])
            self.assertNotIn("notes", renewed["baseline"])
            with self.assertRaisesRegex(frappe.ValidationError, "最早可从"):
                preview_change(save_change("renew", day + timedelta(days=1)))
            ready = preview_change(save_change("renew", day + timedelta(days=2)))
            self.assertIsNone(prepare("adjust")["baseline"]["earliest"])
            adjust = save_change("adjust", day + timedelta(days=1))
            with self.assertRaisesRegex(frappe.ValidationError, "单独办理"):
                preview_change(adjust)
            frappe.db.savepoint("continuation_renew")
            receipt = post(
                "doctor_workstation.confirm", token=ready["token"], request_id=str(uuid4())
            )
            latest = receipt["results"][0]["name"]
            view = {r["name"]: r for r in rpc("doctor_workstation.get_context", key=key)["records"]}
            self.assertEqual(view[latest]["continued_from"], dict(name=original, mode="renew"))
            self.assertEqual(view[original]["continued_to"], latest)
            with self.assertRaisesRegex(frappe.ValidationError, "已有后续"):
                prepare("renew")
            frappe.db.rollback(save_point="continuation_renew")
            effective = str(day) + " 12:30:00"
            stop = post(
                "doctor_workstation.preview_action",
                name=original,
                doctype="Rehab Order",
                modified=str(old.modified),
                action="stop",
                reason="隔离核对停嘱",
                effective_at=effective,
            )
            post("doctor_workstation.confirm", token=stop["token"], request_id=str(uuid4()))
            with self.assertRaisesRegex(frappe.ValidationError, "已登记停止"):
                post("doctor_workstation.confirm", token=ready["token"], request_id=str(uuid4()))
            self.assertEqual(prepare("adjust")["baseline"]["stop_at"], effective)
            with self.assertRaisesRegex(frappe.ValidationError, "最早可从"):
                preview_change(save_change("adjust", day))
            revised = preview_change(adjust)
            self.assertEqual(revised["summary"]["rows"][0]["baseline"]["stop_at"], effective)
            adjustment_receipt = post(
                "doctor_workstation.confirm", token=revised["token"], request_id=str(uuid4())
            )
            new = frappe.get_doc("Rehab Order", adjustment_receipt["results"][0]["name"])
            self.assertEqual(str(new.start_date), str(day + timedelta(days=1)))
            self.assertEqual(new.status, "Authorized")
            self.assertEqual(old.reload().order_digest, previous_digest)
            self.assertEqual(frappe.db.count("Rehab Treatment Hold", {"rehab_order": original}), 1)
        finally:
            frappe.db.rollback(save_point="order_queue")
        draft = post("doctor_workstation.save_draft", **data)

        self.assertEqual(post("doctor_workstation.save_draft", **data)["name"], draft["name"])
        preview = post("doctor_workstation.preview_submit", name=draft["name"], modified=draft["modified"])

        request = str(uuid4())
        result = post("doctor_workstation.confirm", token=preview["token"], request_id=request)

        result2 = post("doctor_workstation.confirm", token=preview["token"], request_id=request)

        self.assertEqual(result["name"], result2["name"])
        orders = frappe.get_all(
            "Rehab Order",
            filters={"patient": patient, "patient_encounter": key[3:]},
            fields=["status", "name"],
        )

        current = rpc("doctor_workstation.get_context", key=key)

        self.assertEqual([r.status for r in orders], ["Authorized"])
        self.assertEqual(len(current["records"]), 1)
        order = orders[0].name
        self.assertIn(project["value"], rpc("doctor_library.picker", **library_args)["recent"])
        frappe.set_user("Administrator")
        category = post_fields("medical_templates.save_category", values={"company":company,"category_title":label})
        frappe.set_user(doctor.user_id)
        draft_chart = post_fields("medical_templates.save", values=dict(template_title=label, company=company,
            scope="Personal", document_kind="Chart", category=category["name"],
            body="患者 {{patient_name}} · 就诊 {{encounter}}"))
        published = post_fields("medical_templates.transition", name=draft_chart["name"],
            expected=str(draft_chart["modified"]), action="publish")
        chart_args = dict(patient=patient, key=key)
        rendered = rpc("physician_chart.preview_template", **chart_args, name=published["name"],kind="Chart")
        self.assertIn(key[3:], rendered["html"])
        self.assertNotIn("{{", rendered["html"])
        chart = rpc("physician_chart.workspace", **chart_args)
        self.assertTrue(chart["writable"])
        self.assertEqual(chart["identity"]["patient"], patient)
        self.assertEqual(chart["history"], [])
        self.assertIn(published["name"], [t["value"] for t in chart["templates"]])
        refs = rpc("physician_chart.references", **chart_args, kind="order")["rows"]
        self.assertEqual([r["name"] for r in refs], [order])
        ref = {field: refs[0][field] for field in ("name", "stamp", "kind")}
        shared = post_fields("medical_templates.save", values=dict(template_title=label, company=company,
            scope="Department", department=dept.name, document_kind="Chart", category=category["name"],
            body="{{company}} {{department}} {{visit_kind}}\n{{order_table}}"))
        pending = post_fields("medical_templates.transition", name=shared["name"],
            expected=str(shared["modified"]), action="submit")
        self.assertFalse(pending["can_review"])
        self.assertFalse(rpc("medical_templates.directory", view="review")["rows"])
        mine = rpc("medical_templates.directory", view="mine", category_name=category["name"])
        self.assertEqual(mine["category_counts"][category["name"]], 2)
        frappe.set_user("Administrator")
        self.assertTrue(rpc("medical_templates.detail", name=pending["name"])["can_review"])
        self.assertEqual(rpc("medical_templates.directory", view="review", category_name=category["name"])["total"], 1)
        post_fields("medical_templates.transition", name=pending["name"], expected=str(pending["modified"]),
                    action="approve", note="隔离审核")
        hospital = post_fields("medical_templates.save", values=dict(template_title=label, company=company,
            scope="Institution", document_kind="Chart", category=category["name"], body="{{visit_kind}}"))
        hospital = post_fields("medical_templates.transition", name=hospital["name"],
            expected=str(hospital["modified"]), action="submit")
        self.assertFalse(hospital["can_review"])
        self.assertTrue(hospital["can_recall"])
        prior = hospital
        revised = post_fields("medical_templates.transition", name=prior["name"],
                              expected=str(prior["modified"]), action="recall")
        self.assertEqual((revised["status"], revised["revision"], revised["previous_template"]),
                         ("Draft", 2, prior["name"]))
        archived = rpc("medical_templates.detail", name=prior["name"])
        self.assertEqual((archived["status"], archived["body"]), ("Discarded", prior["body"]))
        hospital = post_fields("medical_templates.transition", name=revised["name"],
                               expected=str(revised["modified"]), action="submit")
        frappe.set_user(doctor.user_id)
        with self.assertRaises(frappe.PermissionError):
            rpc("medical_templates.detail", name=hospital["name"])
        with patch("rehab.medical_templates.company_function", side_effect=lambda k, c: c == company):
            self.assertFalse(rpc("medical_templates.detail",name=hospital["name"])["previous_template"])
            with self.assertRaises(frappe.PermissionError):
                post_fields("medical_templates.transition", name=hospital["name"],
                            expected=str(hospital["modified"]), action="recall")
            post_fields("medical_templates.transition", name=hospital["name"],
                        expected=str(hospital["modified"]), action="approve", note="院级模板审核")
        self.assertIn(hospital["name"], [t["value"] for t in rpc("physician_chart.workspace", **chart_args)["templates"]])
        scoped = dict(**chart_args, name=shared["name"], kind="Chart", episode="", refs=[ref])
        table = post("physician_chart.preview_selection", **scoped)
        self.assertIn("<table>", table["html"])
        self.assertIn(company, table["html"])
        self.assertNotIn("{{", table["html"])
        with self.assertRaises(frappe.ValidationError):
            post("physician_chart.preview_selection", **dict(scoped, refs=[]))
        with self.assertRaises(frappe.ValidationError):
            post("physician_chart.preview_selection", **dict(scoped, refs=[dict(ref, stamp="bad")]))
        with self.assertRaises(frappe.PermissionError):
            post("physician_chart.preview_selection", **dict(scoped, patient="another"))
        from frappe.utils.html_utils import sanitize_html
        from rehab import physician_chart
        first_html = physician_chart._body(
            '<h3 style="text-align:center">隔离医院</h3><h2 style="text-align:center">门诊病历</h2>'
            '<table><tbody><tr><th colspan="2">主诉</th><td colspan="4"><p>初始正文</p></td></tr></tbody></table>'
            '<p style="text-align:right">医师签名</p>'
        )
        note = dict(**chart_args, client_id=uuid4().hex, expected=0, title="门诊康复病历", complete=False,
                    html=first_html, refs=[ref], template=rendered["template"])
        checked = post("physician_chart.check_outpatient", **chart_args, html="<p>主诉：隔离核对</p>")
        self.assertNotIn("主诉", checked["review"])
        self.assertIn("诊断", checked["review"])
        self.assertFalse(checked["unresolved"])
        saved = post("physician_chart.save", **note)
        self.assertEqual(saved["revision"], 1)
        stored = frappe.db.get_value(physician_chart.NOTE, saved["name"], ["payload_json", "payload_digest"], as_dict=True)
        self.assertNotIn("<", stored.payload_json)
        payload = physician_chart._payload(stored)
        self.assertEqual(payload["html"], first_html)
        legacy = sanitize_html(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        self.assertEqual(physician_chart._payload(frappe._dict(payload_json=legacy, payload_digest=stored.payload_digest)), payload)
        with self.assertRaises(frappe.ValidationError):
            physician_chart._payload(frappe._dict(payload_json=legacy.replace("初始正文", "其他正文"),
                                                 payload_digest=stored.payload_digest))
        from rehab.intake_review import completion
        with patch.dict(frappe.conf, rehab_require_outpatient_chart=1):
            review, _ = completion(frappe.get_doc("Patient Encounter",key[3:]))
            self.assertEqual(review["drafts"], 1)
            self.assertTrue(review["blocked"])
        self.assertEqual(post("physician_chart.save", **note)["revision"], 1)
        with self.assertRaises(frappe.ValidationError):
            post("physician_chart.save", **{**note, "html":"<p>冲突</p>"})
        with self.assertRaises(frappe.ValidationError):
            post("physician_chart.save", **{**note, "expected":1,"refs":[dict(ref, stamp="bad")]})
        with self.assertRaises(frappe.ValidationError):
            post("physician_chart.save", **{**note, "expected":1,"html":"<img src=x>"})
        args = dict(**chart_args, note_key=saved["note_key"])
        note.update(expected=1,html=first_html.replace("初始正文","第二版"))
        self.assertEqual(post("physician_chart.save", **note)["revision"], 2)
        first = rpc("physician_chart.detail", **args, revision=1)
        self.assertEqual(first["html"], first_html)
        self.assertEqual(first["refs"][0]["name"],order)
        self.assertEqual(len(first["versions"]),2)
        self.assertEqual(first["client_id"],note["client_id"])
        with patch("rehab.role_scope.limits_for",return_value=[dict(company=company,departments=[dept.name])]):
            self.assertEqual(rpc("physician_chart.detail",**args,revision=1)["html"],first["html"])
        for rule in (dict(company=company,departments=[other_dept.name]),dict(company="OTHER")):
            with patch("rehab.role_scope.limits_for",return_value=[rule]):
                with self.assertRaises(frappe.PermissionError):
                    rpc("physician_chart.detail",**args,revision=1)
                with self.assertRaises(frappe.PermissionError):
                    post("physician_chart.save",**dict(note,expected=2,html="<p>未授权</p>"))
        frappe.set_user(nurse.user_id)
        with self.assertRaises(frappe.PermissionError):
            rpc("physician_chart.detail", **args)
        frappe.set_user(doctor.user_id)
        note.update(expected=2,complete=True)
        self.assertEqual(post("physician_chart.save", **note)["status"], "Completed")
        self.assertFalse(rpc("physician_chart.detail", **args)["editable"])
        self.assertEqual(rpc("physician_chart.detail", **args)["html"], note["html"])
        from rehab.department_flow import _charts
        original = frappe.get_doc("Patient Encounter", key[3:])
        visit_rows = [(key, str(original.encounter_date), original)]
        self.assertEqual(list(_charts(lambda ip: [] if ip else visit_rows, original.company)),
                         [(key, str(original.encounter_date), "completed")])
        review_args = dict(**args, revision=3, decision="通过", comment="隔离站审核流程验收", confirm=True)
        with self.assertRaises(frappe.PermissionError):
            post("physician_chart.review", **review_args)
        with self.assertRaises(frappe.ValidationError):
            post("physician_chart.save", **{**note,"expected":3,"complete":False})
        self.assertEqual(rpc("doctor_library.history", **library_args), [])
        self.assertIn("progress", current["records"][0])
        self._verify_progress(key, order, reserved=0, completed=0)
        therapist = practitioner(THERAPIST, "Therapist").user_id
        alternate = practitioner(THERAPIST, "Therapist").user_id
        lead = practitioner(LEAD, "Other").user_id
        other_lead = practitioner(LEAD, "Other", other_dept.name).user_id
        self.account(ADMIN)
        room = post(
            "resource_console.save_room",
            values=dict(
                resource_name=label, display_label=label, company=company, department=dept.name, enabled=1
            ),
        )["name"]
        team = post(
            "team_console.save_team",
            company=company,
            department=dept.name,
            team_name=label,
            team_lead=therapist,
            members=[dict(therapist=person, member_role="Member", valid_from=str(now.date()))
                     for person in (therapist, alternate)],
            enabled=1,
            reason="隔离站业务验收",
        )["name"]

        frappe.set_user(doctor.user_id)
        frappe.db.savepoint("two_day_series")
        try:
            first_day = day + timedelta(days=1)
            line = dict(source_line, order_term="Long Term", sessions=2,
                        start_date=str(first_day), end_date=str(first_day + timedelta(days=1)))
            draft = post("doctor_workstation.save_draft", key=key, source_modified=current["context"]["modified"],
                         items=[line], request_id=str(uuid4()))
            review = post("doctor_workstation.preview_submit", name=draft["name"], modified=draft["modified"])
            created = post("doctor_workstation.confirm", token=review["token"], request_id=str(uuid4()))
            new_order = created["results"][0]["name"]
            frappe.set_user(lead)
            self._schedule_order(label, company, dept, first_day, therapist, team, project, new_order,
                                 alternate, days=2)
            frappe.set_user(nurse.user_id)
            self._two_day_booking(new_order, first_day, therapist, room, team)
        finally:
            frappe.db.rollback(save_point="two_day_series")
            frappe.set_user(doctor.user_id)
        source = dict(patient=patient, encounter_key=key)
        course = rpc("patient_course_console.workspace", **source)

        if done(MARKER):
            self.assertTrue(current["visit"]["row"]["can_complete"])
            self.assertFalse(course["plan_missing_permissions"])
        else:
            self.assertTrue(current["visit"]["row"]["completion_blocker"])
            self.assertEqual(set(course["plan_missing_permissions"]), {"read", "create"})
        episode = post(
            "patient_course_console.create",
            **source,
            request=str(uuid4()),
            title=label,
            team=team,
            starts_on=str(now.date()),
            ends_on=str(day),
            indication="隔离验收",
        )

        baseline_scale = self._assess(create, label, key, patient, doctor, therapist, day, now, leads=(lead,other_lead,alternate))
        # A plan is a clinical proposal. Only the original order should exist after review and revision.
        path = dict(patient=patient, key=key, episode=episode["name"])
        snapshot = rpc("doctor_pathway.workspace", **path)
        self.assertEqual(snapshot["chart"]["completed"], 1)
        self.assertEqual(snapshot["focus"], episode["name"])
        self.assertEqual([a["stage"] for a in snapshot["reports"]], ["Initial"])
        base = snapshot["reports"][0]["name"]
        initial_state = rpc("initial_assessment.report", patient=patient, key=key)
        link = dict(number=initial_state["number"], index=0)
        refs = rpc("physician_chart.references", key=key, patient=patient, kind="initial_report")
        self.assertEqual(refs["rows"][0]["name"], link["number"])
        self.assertIn("隔离基线", refs["rows"][0]["body"])
        self.assertIn("隔离诊断甲", refs["rows"][0]["body"])
        self.assertIn("QA-01", refs["rows"][0]["body"])
        post(
            "patient_course_console.save_goal",
            **source,
            episode=episode["name"],
            request=str(uuid4()),
            goal=dict(
                title="隔离目标",
                goal_type="Short Term",
                metric=dict(label="测试距离",unit="米",baseline=10,target=0),
                description="核对基线",
                baseline=base,
                initial_problem=link,
                method="评估",
                due_on=str(day),
                baseline_observation="初评",
                target="复评",
            ),
        )
        (goal,) = rpc("doctor_pathway.workspace", **path)["goals"]
        self.assertEqual(goal["initial_problem"]["number"],link["number"])
        self.assertEqual(goal["initial_problem"]["score"],2)
        self.assertEqual(goal["initial_problem"]["rehab_diagnosis"], "隔离诊断甲")
        self.assertEqual(goal["initial_problem"]["severity"], "轻度")
        self.assertEqual(rpc("patient_course_console.workspace", **source)["goals"][0]["initial_problem"]["diagnosis_code"], "QA-01")
        report = rpc("assessment_progress.view", patient=patient, key=key)
        self.assertEqual(report["groups"][0]["goals"][0]["name"], goal["name"])
        with self.assertRaises(frappe.PermissionError):
            rpc("assessment_progress.view", patient=patient + "bad", key=key)
        ref = rpc("physician_chart.references", patient=patient, key=key, kind="progress")["rows"][
            0
        ]
        self.assertEqual(ref["name"], base)
        self.assertIn("2 分", ref["body"])
        from rehab import assessment_progress

        with (
            patch("rehab.assessment_report_api.options", return_value={"can_print": True}),
            patch.object(assessment_progress, "_goal_data", return_value=[]),
        ):
            g = rpc("assessment_progress.view", patient=patient, key=key)["groups"][0]
            with self.assertRaises(frappe.ValidationError):
                post(
                    "assessment_progress.prepare",
                    patient=patient,
                    key=key,
                    id=g["id"],
                    stamp="stale",
                    request_id=str(uuid4()),
                )
            result = post(
                "assessment_progress.prepare",
                patient=patient,
                key=key,
                id=g["id"],
                stamp=g["stamp"],
                request_id=str(uuid4()),
            )
            self.assertEqual(result["groups"][0]["stamp"], g["stamp"])
        with patch("rehab.assessment_report_api.options", return_value={"can_print": False}):
            with self.assertRaises(frappe.PermissionError):
                post(
                    "assessment_progress.prepare",
                    patient=patient,
                    key=key,
                    id=report["groups"][0]["id"],
                    stamp=report["groups"][0]["stamp"],
                    request_id=str(uuid4()),
                )
        item = dict(
            therapy_type=project["value"],
            sessions=1,
            starts_on=str(now.date()),
            ends_on=str(day),
            team=team,
            responsible_role="Rehab Therapist",
            purpose="隔离验收",
            resource="项目资质",
            frequency="每天一次",
            schedule={
                k: source_line["prescription"][k]
                for k in ("period_kind", "period_days", "period_limit", "planned_duration")
            },
            goal_ids=[goal["name"]],
        )
        plan = dict(
            title="隔离方案",
            goals=[goal["name"]],
            items=[item],
            starts_on=str(now.date()),
            ends_on=str(day),
            review_on=str(day),
            assessment=base,
        )
        template_body = dict(
            span=2,
            review_day=2,
            items=[
                dict(
                    therapy_type=item["therapy_type"],
                    sessions=1,
                    first=1,
                    last=2,
                    review_day=None,
                    schedule=item["schedule"],
                )
            ],
        )
        pref = dict(
            key=key,
            action="save",
            scope="personal",
            title="个人安排",
            body=template_body,
            request_id=str(uuid4()),
        )
        preset = post("plan_presets.change", **pref)
        self.assertEqual(preset, post("plan_presets.change", **pref))
        self.assertEqual(preset["version"], 1)
        with self.assertRaises(frappe.ValidationError):
            post("plan_presets.change", **dict(pref, title="另一份"))
        first_args = dict(
            **path, action="plan_save", plan=plan, preset=preset, request=str(uuid4())
        )
        saved_plan = post("doctor_pathway.change", **first_args)
        self.assertEqual(saved_plan["name"], post("doctor_pathway.change", **first_args)["name"])
        with self.assertRaises(frappe.ValidationError):
            post(
                "doctor_pathway.change",
                **path,
                action="plan_submit",
                name=saved_plan["name"],
                modified=saved_plan["modified"],
                reviewer=doctor.user_id,
                request=str(uuid4()),
            )
        second_doctor = practitioner(PHYSICIAN, "Doctor")
        # The disposable reviewer needs authorized access to this patient's baseline report.
        frappe.get_doc("User", second_doctor.user_id).add_roles("Physician")
        frappe.get_doc(
            dict(
                doctype="User Permission",
                user=second_doctor.user_id,
                allow="Healthcare Practitioner",
                for_value=doctor.name,
                apply_to_all_doctypes=1,
            )
        ).insert()
        frappe.get_doc(
            dict(
                doctype="Rehab Individual Authorization",
                account=second_doctor.user_id,
                function_key="Rehab Clinical Reviewer",
                enabled=1,
                reason="隔离验收方案复核",
            )
        ).insert()
        frappe.clear_cache(user=second_doctor.user_id)
        frappe.set_user(doctor.user_id)
        self.assertEqual(
            rpc(
                "doctor_pathway.reviewers",
                **path,
                name=saved_plan["name"],
                keyword=second_doctor.user_id,
            ),
            [],
        )
        with self.assertRaises(frappe.PermissionError):
            post(
                "doctor_pathway.change",
                **path,
                action="plan_submit",
                name=saved_plan["name"],
                modified=saved_plan["modified"],
                reviewer=second_doctor.user_id,
                request=str(uuid4()),
            )
        frappe.set_user("Administrator")
        frappe.get_doc(
            dict(
                doctype="Rehab Individual Authorization",
                account=second_doctor.user_id,
                function_key="Rehab Auditor",
                enabled=1,
                reason="隔离验收查阅评估",
            )
        ).insert()
        frappe.set_user(second_doctor.user_id)
        with self.assertRaises(frappe.PermissionError):
            post("physician_chart.review", **review_args)
        frappe.set_user("Administrator")
        grant = dict(action="grant", key="Rehab Chart Reviewer", company=company,
                     user=second_doctor.user_id, until=frappe.utils.today(),reason="隔离站病历审核")
        token = post("role_workspace.preview", **grant)["token"]
        post("role_workspace.apply_change", **grant,token=token)
        frappe.set_user(second_doctor.user_id)
        with self.assertRaises(frappe.PermissionError):
            post("physician_chart.review", **{**review_args, "revision":1})
        # The original note cites an order unavailable to this reviewer. Even a
        # valid grant cannot disclose or approve that note.
        with self.assertRaises(frappe.PermissionError):
            post("physician_chart.review", **review_args)
        frappe.db.savepoint("independent_review")
        frappe.set_user(doctor.user_id)
        simple = post("physician_chart.save", key=review_args["key"], patient=patient, client_id=uuid4().hex,
                      title="单独审核病历",html="<p>无引用资料</p>",expected=0, complete=True, refs=[])
        review_args.update(note_key=simple["note_key"],revision=1)
        frappe.set_user(second_doctor.user_id)
        self.assertTrue(post("physician_chart.review", **review_args)["saved"])
        with self.assertRaises(frappe.PermissionError):
            post("physician_chart.review", **review_args)
        frappe.set_user(doctor.user_id)
        result = rpc("physician_chart.detail", key=review_args["key"],patient=patient,note_key=review_args["note_key"])
        self.assertEqual(result["review"].decision,"通过")
        self.assertFalse(result["editable"])
        frappe.db.rollback(save_point="independent_review")
        frappe.set_user("Administrator")
        frappe.clear_cache(user=second_doctor.user_id)
        frappe.set_user(doctor.user_id)
        frappe.db.savepoint("initial_amend")
        try:
            who = second_doctor.user_id
            bound = dict(patient=patient, key=key)
            options = rpc("assessment_amendments.reviewers", **bound, keyword=who)
            self.assertIn(who, [r["value"] for r in options])
            proposed = dict(initial_state["report"], conclusion="更正后结论")
            proposed["problems"] = [
                dict(
                    proposed["problems"][0],
                    rehab_diagnosis="隔离诊断乙", diagnosis_code="QA-02",
                    domain="运动功能",
                    priority="高",
                    severity="中度",
                    demand="诉求",
                )
            ]
            args = dict(
                **bound, version=initial_state["version"], reason="隔离更正", report=proposed
            )
            with self.assertRaises(frappe.PermissionError):
                post(
                    "assessment_amendments.propose",
                    **args,
                    reviewer=doctor.user_id,
                    request_id=str(uuid4()),
                )
            entry = post(
                "assessment_amendments.propose", **args, reviewer=who, request_id=str(uuid4())
            )
            decision = dict(
                name=entry["name"],
                version=args["version"],
                decision="approve",
                opinion="已核对",
                request_id=str(uuid4()),
            )
            with self.assertRaises(frappe.PermissionError):
                post("assessment_amendments.decide", **decision)
            frappe.set_user(who)
            self.assertIn(entry["name"], [r["name"] for r in rpc("assessment_amendments.inbox")])
            result = post("assessment_amendments.decide", **decision)
            with self.assertRaises(frappe.PermissionError):
                post("assessment_amendments.decide", **decision)
            frappe.set_user(doctor.user_id)
            current = rpc("initial_assessment.report", **bound)
            self.assertEqual(current["number"], result["number"])
            self.assertEqual(current["report"], proposed)
            versions = rpc("assessment_amendments.history", **bound)["versions"]
            self.assertEqual(versions[0]["previous"], link["number"])
            self.assertEqual(versions[1]["report"], initial_state["report"])
            frozen = rpc("doctor_pathway.workspace", **path)["goals"][0]["initial_problem"]
            self.assertEqual((frozen["rehab_diagnosis"], frozen["diagnosis_code"]), ("隔离诊断甲", "QA-01"))
            self.assertEqual(
                rpc("doctor_pathway.workspace", **path)["goals"][0]["initial_problem"]["number"],
                link["number"],
            )
        finally:
            frappe.db.rollback(save_point="initial_amend")
            frappe.set_user(doctor.user_id)
        self.assertIn(
            second_doctor.user_id,
            [
                r["value"]
                for r in rpc(
                    "doctor_pathway.reviewers",
                    **path,
                    name=saved_plan["name"],
                    keyword=second_doctor.user_id,
                )
            ],
        )

        self._plan_templates(key, second_doctor.user_id, preset, pref, first_args)

        def evaluate_goal(stage):
            observed = now_datetime()
            self._assess(
                create, label if stage == "Final" else label + stage, key, patient, doctor,
                therapist, day, observed, stage, episode["name"],
                reuse=baseline_scale if stage == "Final" else None,
            )
            snapshot = rpc("doctor_pathway.workspace", **path)
            (assessment,) = [r for r in snapshot["reports"] if r["stage"] == stage]
            if stage == "Interim":
                self.assertEqual(snapshot["interim"]["reports"], [assessment["name"]])
                self.assertEqual(snapshot["interim"]["pending"], [])
                self.assertEqual(snapshot["interim"]["nodes"][0]["day"], str(day))
                detail = rpc("interim_review.view", **path, assessment=assessment["name"])
                self.assertIsNone(detail["goals"][0]["reading"])
                self.assertIsNone(detail["comparison"]["baseline"])  # distinct published scale
                self.assertEqual(detail["comparison"]["current"]["score"], 2)
                with patch("rehab.assessment_progress._course", return_value="different-episode"):
                    with self.assertRaisesRegex(frappe.ValidationError, "疗程"):
                        post(
                            "doctor_pathway.change", **path, action="plan_save",
                            plan=dict(plan, assessment=assessment["name"]), request=str(uuid4()),
                        )
                with self.assertRaises(frappe.PermissionError):
                    rpc("interim_review.view", **path, assessment=base)
                with self.assertRaises(frappe.PermissionError):
                    rpc("interim_review.view", **dict(path, patient=patient + "-other"), assessment=assessment["name"])
            else:
                with self.assertRaises(frappe.PermissionError):
                    rpc("interim_review.view", **path, assessment=assessment["name"])
            post(
                "doctor_pathway.change",
                **path,
                action="goal_evaluate",
                name=goal["name"],
                modified=snapshot["goals"][0]["modified"],
                request=str(uuid4()),
                evaluation=dict(
                    assessment=assessment["name"],
                    observation=stage,
                    actual=5 if stage=="Interim" else 0,
                    observed_at=str(observed),
                    outcome="Achieved",
                    recommendations="隔离复核",
                ),
            )
            self.assertEqual(
                rpc("doctor_pathway.workspace", **path)["goals"][0]["evaluation"]["observation"],
                stage,
            )
            history = rpc("goal_followup.history", **path, name=goal["name"])
            self.assertFalse(history["restricted"])
            entry = history["entries"][0]
            self.assertEqual(entry["percent"], 50 if stage == "Interim" else 100)
            self.assertEqual(entry["actual"], 5 if stage == "Interim" else 0)
            self.assertEqual(len(history["entries"]), 1 if stage == "Interim" else 2)
            mid = snapshot["interim"]["reports"][0]
            reading = rpc("interim_review.view", **path, assessment=mid)["goals"][0]["reading"]
            self.assertEqual((reading["assessment"], reading["percent"], reading["actual"]), (mid, 50, 5))
            live = rpc("patient_course_console.workspace", patient=patient, encounter_key=key)
            self.assertEqual(live["goals"][0]["evaluation"]["percent"], entry["percent"])
            self.assertEqual(live["goals"][0]["metric"]["target"], 0)
            reviewed = rpc("assessment_progress.view", patient=patient, key=key)
            check = [
                g
                for series in reviewed["groups"]
                for g in series["goals"]
                if g["name"] == goal["name"]
            ]
            self.assertEqual(check[0]["observed"], stage)
            self.assertEqual(check[0]["outcome"], "Achieved")
            linked = rpc("assessment_progress.view", **path)
            self.assertIn(
                assessment["name"], [p["name"] for g in linked["groups"] for p in g["points"]]
            )
            return assessment

        for turn in range(2):
            token = None
            if turn:
                current = rpc("doctor_pathway.workspace", **path)["plans"][0]
                self.assertEqual(current["status"], "Effective")
                self.assertTrue(current["can_revise"])
                scope = dict(**path, plan=current["name"])
                invite = dict(
                    **scope,
                    action="open",
                    modified=current["modified"],
                    confirmed=True,
                    title="协作核对",
                    question="请核对目标",
                    due_at=str(frappe.utils.add_days(frappe.utils.now_datetime(), 1)),
                    members=[
                        dict(user=second_doctor.user_id, discipline="功能评估"),
                        dict(user=therapist, discipline="治疗实施"),
                    ],
                )
                choices = rpc(
                    "plan_consult.candidates",
                    **scope,
                    modified=current["modified"],
                    keyword=second_doctor.user_id,
                )
                self.assertEqual(choices["items"][0]["value"], second_doctor.user_id)

                def consult(**data):
                    return post(
                        "plan_consult.change",
                        **dict(dict(request=str(uuid4()), confirmed=True, **scope), **data),
                    )

                with self.assertRaises(frappe.ValidationError):
                    consult(**dict(invite, members=[dict(user=doctor.user_id, discipline="重复")]))
                with self.assertRaises(frappe.PermissionError):
                    consult(**invite)
                # Only this isolated fixture can read the physician's encounter.
                frappe.set_user("Administrator")
                frappe.get_doc("User", therapist).add_roles("Physician")
                frappe.get_doc(
                    dict(
                        doctype="User Permission",
                        user=therapist,
                        allow="Healthcare Practitioner",
                        for_value=doctor.name,
                        apply_to_all_doctypes=1,
                    )
                ).insert()
                frappe.clear_cache(user=therapist)
                frappe.set_user(doctor.user_id)
                action_id = str(uuid4())
                meeting = consult(**invite, request=action_id)
                self.assertEqual(consult(**invite, request=action_id)["name"], meeting["name"])
                with self.assertRaises(frappe.ValidationError):
                    consult(**invite)
                mid = meeting["name"]

                def submit(row, action="opinion", **fields):
                    return consult(name=mid, modified=row["modified"], action=action, **fields)

                with self.assertRaises(frappe.PermissionError):
                    post_fields(
                        "clinical_v8_api.command",
                        action="mdt_save_minutes",
                        request=str(uuid4()),
                        data=dict(
                            name=mid, expected_modified=meeting["modified"], conclusion="旧入口"
                        ),
                    )
                with self.assertRaises(frappe.ValidationError):
                    consult(**dict(invite, title="另一个主题"), request=action_id)
                decision = dict(note="建议调整", result="revise")
                with self.assertRaises(frappe.ValidationError):
                    submit(meeting, "conclude", **decision)
                with self.assertRaises(frappe.PermissionError):
                    submit(meeting, opinion="跨患者", patient="other")
                frappe.set_user("Administrator")
                with self.assertRaises(frappe.PermissionError):
                    rpc("plan_consult.detail", name=mid)
                frappe.set_user(second_doctor.user_id)
                self.assertEqual(rpc("plan_consult.inbox")["items"][0]["name"], mid)
                with self.assertRaises(frappe.PermissionError):
                    submit(meeting, "cancel", note="非主持")
                stated = submit(meeting, opinion="复核意见")
                with self.assertRaises(frappe.TimestampMismatchError):
                    submit(meeting, opinion="过期意见")
                updated = submit(stated, opinion="调整意见", disagreement="目标需复查")
                self.assertEqual(
                    rpc("plan_consult.detail", name=mid)["participants"][1]["revision"], 2
                )
                frappe.set_user(therapist)
                self.assertEqual(
                    rpc("plan_consult.detail", name=mid)["participants"][2]["role"], "治疗师"
                )
                professional = submit(updated, opinion="治疗实施意见")
                frappe.set_user(doctor.user_id)
                ready = submit(professional, opinion="主持意见")
                with self.assertRaises(frappe.ValidationError):
                    submit(ready, "conclude", **decision)
                finished = submit(ready, "conclude", **decision, resolution="先复评")
                self.assertEqual(finished["status"], "Completed")
                with self.assertRaises(frappe.ValidationError):
                    submit(finished, opinion="锁定")
                self.assertEqual(
                    rpc("plan_consult.detail", name=mid)["decision"]["note"], "建议调整"
                )
                follow_up = consult(**invite)
                mid = follow_up["name"]
                frappe.set_user("Administrator")
                frappe.get_doc("User", therapist).remove_roles("Physician")
                frappe.clear_cache(user=therapist)
                frappe.set_user(therapist)
                with self.assertRaises(frappe.PermissionError):
                    rpc("plan_consult.detail", name=mid)
                frappe.set_user(doctor.user_id)
                interim = evaluate_goal("Interim")
                check = dict(**path, name=current["name"], modified=current["modified"],
                             action="continue", assessment=interim["name"])
                preview = "plan_execution.preview"
                transition = "plan_execution.transition"
                with self.assertRaises(frappe.PermissionError):
                    rpc(preview, **dict(check, assessment=base))
                with self.assertRaisesRegex(frappe.ValidationError, "中期评估"):
                    rpc(preview, **dict(check, assessment=None))
                with patch("rehab.assessment_progress._course", return_value="other"):
                    with self.assertRaisesRegex(frappe.ValidationError, "疗程"):
                        rpc(preview, **check)
                frappe.set_user(second_doctor.user_id)
                with self.assertRaises(frappe.PermissionError):
                    rpc(preview, **check)
                frappe.set_user(doctor.user_id)
                intent = dict(**check, confirmed=True, note="继续隔离方案", next_review=str(day),
                              token=rpc(preview, **check)["token"], request=str(uuid4()))
                with self.assertRaises(frappe.ValidationError):
                    post(transition, **dict(intent, confirmed=False))
                with self.assertRaises(frappe.ValidationError):
                    post(transition, **dict(intent, token="stale"))
                with self.assertRaisesRegex(frappe.ValidationError, "下次复评"):
                    post(transition, **dict(intent, next_review=str(now.date())))
                old_pause = rpc(preview, **dict(check, action="pause"))["token"]
                continued = post(transition, **intent)
                self.assertEqual(continued["status"], "Effective")
                self.assertEqual(continued["modified"], current["modified"])
                with self.assertRaisesRegex(frappe.ValidationError, "重新核对"):
                    post(transition, **dict(check, action="pause", token=old_pause, note="过期预览",
                                            confirmed=True, request=str(uuid4())))
                self.assertEqual(post(transition, **intent)["operation"], continued["operation"])
                with self.assertRaisesRegex(frappe.ValidationError, "已记录"):
                    post(transition, **dict(intent, request=str(uuid4())))
                after = rpc("doctor_pathway.workspace", **path)
                self.assertEqual(after["plans"][0]["content"], current["content"])
                decision = after["plans"][0]["history"][0]
                self.assertEqual(decision["assessment"], interim["name"])
                self.assertEqual(decision["note"], "继续隔离方案")
                self.assertTrue(after["interim"]["nodes"][0]["continued"])
                with patch("rehab.assessment_progress._course", return_value="other"):
                    hidden = rpc("doctor_pathway.workspace", **path)
                    self.assertTrue(hidden["plans"][0]["history"][0]["restricted"])
                    self.assertNotIn("继续隔离方案", str(hidden))
                saved_plan = post(
                    "doctor_pathway.change",
                    **path,
                    action="plan_save",
                    previous=current["name"],
                    modified=current["modified"],
                    plan={
                        **plan,
                        "reason": "隔离调整",
                        "title": "新版",
                        "assessment": interim["name"],
                    },
                    request=str(uuid4()),
                )
                token = rpc("doctor_pathway.impact", **path, name=saved_plan["name"])["token"]
                revision = dict(**path, name=saved_plan["name"], modified=saved_plan["modified"])
                pair = rpc("course_journey.compare", **revision)
                self.assertEqual(pair["before"]["name"], current["name"])
                self.assertEqual(pair["after"]["content"]["reason"], "隔离调整")
                with self.assertRaises(frappe.TimestampMismatchError):
                    rpc("course_journey.compare", **dict(revision, modified="old"))
                with self.assertRaises(frappe.PermissionError):
                    rpc("course_journey.compare", **dict(revision, patient="other"))
                frappe.set_user(second_doctor.user_id)
                with self.assertRaises(frappe.PermissionError):
                    rpc("course_journey.compare", **revision)
                self.assertNotIn(saved_plan["name"], str(rpc("course_journey.timeline", **path)))
                frappe.set_user(doctor.user_id)
            submitted = post(
                "doctor_pathway.change",
                **path,
                action="plan_submit",
                name=saved_plan["name"],
                modified=saved_plan["modified"],
                token=token,
                reviewer=second_doctor.user_id,
                request=str(uuid4()),
            )
            if turn:

                def change_prior(action, modified):
                    check = dict(**path, name=current["name"], action=action, modified=modified)
                    if action == "pause":
                        check["assessment"] = interim["name"]
                    impact = rpc("plan_execution.preview", **check)
                    return post(
                        "plan_execution.transition",
                        **check,
                        token=impact["token"],
                        note="修订中状态核对",
                        confirmed=True,
                        request=str(uuid4()),
                    )

                paused = change_prior("pause", current["modified"])
                paused_view = next(p for p in rpc("doctor_pathway.workspace", **path)["plans"]
                                   if p["name"] == current["name"])
                self.assertEqual(paused_view["status"], "Suspended")
                self.assertEqual(paused_view["history"][0]["assessment"], interim["name"])
                self.assertEqual(paused_view["history"][0]["note"], "修订中状态核对")
                self.assertFalse(rpc("plan_consult.detail", name=mid)["current"])
                with self.assertRaises(frappe.ValidationError):
                    submit(follow_up, opinion="已变更")
                self.assertEqual(
                    submit(follow_up, "cancel", note="方案已暂停")["status"], "Cancelled"
                )
                with self.assertRaises(frappe.ValidationError):
                    change_prior("terminate", paused["modified"])
                frappe.set_user(second_doctor.user_id)
                with self.assertRaises(frappe.ValidationError):
                    post(
                        "doctor_pathway.change",
                        **path,
                        action="plan_review",
                        name=saved_plan["name"],
                        modified=submitted["modified"],
                        decision="approve",
                        note="核对中",
                        request=str(uuid4()),
                    )
                frappe.set_user(doctor.user_id)
                self.assertEqual(change_prior("resume", paused["modified"])["status"], "Effective")
            frappe.set_user(second_doctor.user_id)
            pending = next(
                row
                for row in rpc("doctor_pathway.workspace", **path)["plans"]
                if row["name"] == saved_plan["name"]
            )
            self.assertEqual(pending["status"], "Pending Review")
            self.assertTrue(pending["reviewable"])
            if turn:
                pair = rpc("course_journey.compare", **dict(revision, modified=pending["modified"]))
                self.assertTrue(pair["after"]["reviewable"])
                self.assertEqual(pair["before"]["status"], "Effective")
            decision = post(
                "doctor_pathway.change",
                **path,
                action="plan_review",
                decision="approve",
                note="已核对",
                name=saved_plan["name"],
                modified=submitted["modified"],
                request=str(uuid4()),
            )
            self.assertEqual(decision["status"], "Effective")
            frappe.set_user(doctor.user_id)
        self.assertEqual(
            sorted(p["status"] for p in rpc("doctor_pathway.workspace", **path)["plans"]),
            ["Effective", "Superseded"],
        )
        self.assertEqual(frappe.db.count("Rehab Order", filters={"patient": patient}), 1)
        with self.assertRaises(frappe.ValidationError):
            post(
                "doctor_pathway.change",
                **path,
                action="goal_evaluate",
                name=goal["name"],
                modified=rpc("doctor_pathway.workspace", **path)["goals"][0]["modified"],
                evaluation={"assessment": base},
                request=str(uuid4()),
            )
        frappe.db.savepoint("active_plan")
        try:
            self._plan_cycle(path, source_line, second_doctor.user_id)
        finally:
            frappe.db.rollback(save_point="active_plan")
            frappe.set_user(doctor.user_id)
        arguments = dict(
            **source,
            episode=episode["name"],
            order=order,
            modified=str(frappe.db.get_value("Rehab Order", order, "modified")),
            request=str(uuid4()),
        )
        finish = dict(
            key=key,
            modified=str(frappe.db.get_value("Patient Encounter", key[3:], "modified")),
            action="complete",
            request_id=str(uuid4()),
            reason="隔离验收",
        )
        if not done(MARKER):
            with self.assertRaises(frappe.PermissionError):
                post("patient_visit_console.preview_complete", **finish)
            with self.assertRaises(frappe.PermissionError):
                post("patient_course_console.attach_order", **arguments)
            frappe.set_user("Administrator")
            # The hospital grants native permissions separately. This only changes the disposable test doctor.
            frappe.get_doc("User", doctor.user_id).add_roles("Physician", "Healthcare Administrator")
            frappe.set_user(doctor.user_id)

        self.assertFalse(rpc("patient_course_console.workspace", **source)["plan_missing_permissions"])
        self.assertNotIn("completion_blocker", rpc("patient_visit_console.get_detail", key=key)["row"])
        arguments["request"] = str(uuid4())
        linked = post("patient_course_console.attach_order", **arguments)
        self.assertEqual(linked["order"], order)

        if done(MARKER):
            self._check_visit_scope(key, linked["name"], doctor.user_id)
        preview = post("patient_visit_console.preview_complete", **finish)
        self.assertTrue(preview["checks"]["completed"])
        self.assertTrue(preview["checks"]["ack_required"])
        with self.assertRaises(frappe.ValidationError):
            post("patient_visit_console.confirm_complete", token=preview["token"])
        with patch.dict(frappe.conf, rehab_require_outpatient_chart=1):
            with patch("rehab.intake_review.completion", return_value=(preview["checks"], "stale")):
                with self.assertRaises(frappe.ValidationError):
                    post("patient_visit_console.confirm_complete", token=preview["token"], chart_checked=True)
        completed = post("patient_visit_console.confirm_complete", token=preview["token"], chart_checked=True)
        self.assertEqual(completed["key"], key)
        finished, = post("doctor_reception.queue", keyword=key[3:], state="completed")["rows"]
        self.assertEqual(finished["action"], "view")
        with self.assertRaises(frappe.PermissionError):
            post("doctor_reception.start", key=key, patient=patient, modified=str(finished["modified"]))
        frappe.set_user(nurse.user_id)
        advice = rpc("patient_visit_console.intake_advice", patient=patient, company=company)
        self.assertEqual(advice["recent"]["key"], key)
        self.assertEqual(advice["recent"]["doctor"]["value"], doctor.name)
        self.assertNotIn("diagnosis", advice["recent"])
        self.assertIsNotNone(advice["booking"])
        self.assertIsNotNone(advice["booking"]["times"])
        self.assertIsNotNone(advice["booking"]["pending"])
        followup, _ = save("patient_visit_console", dict(
            patient=patient, company=company, practitioner=doctor.name, appointment_type=appointment.name,
            encounter_date=str(now.date()), encounter_time=str(now.time()), rehab_visit_type="复诊",
            rehab_visit_reason="隔离站核对历史引用",
        ))
        frappe.set_user(doctor.user_id)
        prior = rpc("doctor_library.history", key=followup["key"], care_setting="Outpatient")
        self.assertEqual([r["name"] for r in prior], [order])
        history = rpc("physician_chart.workspace", key=followup["key"], patient=patient)["history"]
        self.assertEqual([r["note_key"] for r in history],[saved["note_key"]])
        self.assertEqual(rpc("physician_chart.older", key=followup["key"], patient=patient,offset="25")["history"],[])
        self.assertEqual(rpc("physician_chart.references", key=followup["key"], patient=patient, kind="order")["rows"],[])
        self.assertEqual(prior[0]["schedule"]["period_limit"], 1)
        self.assertNotIn("risk", prior[0]["schedule"])
        self.assertNotIn("notes", prior[0])
        self.assertNotIn("clinical_reviewer", prior[0])
        frappe.set_user(lead)
        self.assertEqual(self._counts()["dispatch"], 1)
        self.assertTrue(rpc("workstation_summary.get_summary")["can_view_order_quality"])
        quality_filters = dict(company=company, department=dept.name, days="7")
        options = rpc("order_quality.options")
        self.assertTrue(options["pinned"])
        self.assertEqual(options["departments"], [dept.name])
        with self.assertRaises(frappe.ValidationError):
            rpc("order_quality.get_board", company=company, days="365")
        # The isolated order starts tomorrow. Advance the reporting clock, not the order.
        def quality_board(**filters):
            with patch("rehab.order_quality.now_datetime", return_value=now + timedelta(days=1)):
                return rpc("order_quality.get_board", **filters)

        before = rpc("order_quality.get_board", company=company)
        self.assertNotIn(order, [row["name"] for row in before["rows"]])
        quality = quality_board(company=company)
        self.assertEqual(frappe.local.response_headers["Cache-Control"], "private, no-store")
        self.assertEqual(quality["department"], dept.name)
        self.assertIsNone(quality["analysis"])
        checked = next(row for row in quality["rows"] if row["name"] == order)
        self.assertIn("unassigned", checked["flags"])
        self.assertEqual(checked["dispatch"], "pending")
        self.assertEqual(
            set(checked),
            {
                "name",
                "department",
                "project",
                "start",
                "end",
                "status",
                "dispatch",
                "stop",
                "planned",
                "completed",
                "reserved",
                "remaining",
                "flags",
            },
        )
        frappe.set_user(nurse.user_id)
        blocked = rpc("booking_console.pending_orders", keyword=order, stage="blocked")
        self.assertEqual(blocked["total"], 1)
        self.assertIn("责任分派", blocked["data"][0]["reason"])
        with self.assertRaises(frappe.ValidationError):
            rpc("booking_console.pending_orders", keyword=order, stage="everything")
        with self.assertRaises(frappe.PermissionError):
            rpc("dispatch_console.get_booking_handoff", name=order)
        frappe.set_user(lead)
        effective,person = self._schedule_order(label,company,dept,day,therapist,team,project,order,alternate)
        handoff = rpc("dispatch_console.get_booking_handoff", name=order)
        self.assertFalse(handoff["can_book"])
        self.assertEqual(handoff["booking_stage"], "first")
        self.assertEqual(handoff["booking_date"], str(day))
        self.assertNotIn("clinical_notes", handoff)
        frappe.db.savepoint("alternate_assignment")
        try:
            assigned = rpc("dispatch_console.get_orders", keyword=order, view="all")["data"][0]
            swap = post("dispatch_console.preview_change", name=order, action="adjust",
                        modified=assigned["modified"], assignment_token=assigned["assignment_token"],
                        team=team, therapist=alternate, effective_from=effective, reason="隔离站改派验收")
            self.assertEqual(post("dispatch_console.confirm_change", token=swap["token"])["action"], "adjust")
            changed = rpc("dispatch_console.get_orders", keyword=order, view="assigned")["data"]
            self.assertEqual([o["assigned_to"] for o in changed], [alternate])
            self.assertFalse(frappe.db.exists("Rehab Treatment Task", {"rehab_order":order}))
        finally:
            frappe.db.rollback(save_point="alternate_assignment")

        frappe.set_user(nurse.user_id)
        due = rpc("booking_console.pending_orders", keyword=order)
        targeted = rpc("booking_console.pending_orders", patient=patient, company=company)
        self.assertEqual([r["name"] for r in targeted["data"]], [order])
        self.assertEqual(rpc("patient_visit_console.intake_advice",patient=patient,company=company)["booking"]["pending"]["total"],1)

        planning = rpc("booking_console.planning", name=order, date=str(day))

        self.assertEqual(due["total"], 1)
        self.assertEqual(due["stage_counts"], dict(first=1, followup=0, blocked=0))
        self.assertEqual(due["data"][0]["first_date"], handoff["booking_date"])
        self.assertEqual(due["data"][0]["assignment_from"], effective)
        self.assertEqual(due["data"][0]["duration"], planning["duration"])
        with patch("rehab.dispatch_console.counts", side_effect=frappe.ValidationError("inconsistent")):
            self.assertEqual(rpc("booking_console.pending_orders", keyword=order)["total"], 0)
            inconsistent = rpc("booking_console.pending_orders", keyword=order, stage="blocked")
            self.assertIsNone(inconsistent["data"][0]["counts"]["remaining"])
            self.assertIn("次数需要核对", inconsistent["data"][0]["reason"])
        self.assertEqual(rpc("booking_console.pending_orders", keyword=order, stage="followup")["total"], 0)
        self.assertFalse(planning["booking_error"])
        slots = post("booking_console.slots", name=order, date=str(day), room=room, therapist=therapist)

        self.assertTrue(slots["slots"])
        self.assertEqual(person.get("first_gap"), slots["slots"][0]["starts_at"])
        self._fixed_slots(project["value"], company, dept.name, order, day, team, room, lead, effective,
                          person["duration"], therapist)
        selected = slots["slots"][0]
        values = dict(
            rehab_order=order,
            assigned_to=therapist,
            starts_at=selected["starts_at"],
            ends_at=selected["ends_at"],
            room=room,
            equipment_list=[],
            collaborators=[],
            therapy_team=team,
            risk_acknowledged=1,
            request_id=str(uuid4()),
        )
        self._booking_course(values, day, lead)
        awaiting = self._counts()["booking"]
        booking = post("booking_console.create", **values)
        self.assertEqual(frappe.db.get_value("Rehab Booking Wait", {"booked_task": booking["task"]["name"]}, "status"), "Booked")
        task = booking["task"]["name"]
        self.assertFalse(booking["reused"])
        retry = post("booking_console.create", **values)
        self.assertTrue(retry["reused"])
        self.assertEqual(task, retry["task"]["name"])
        overview = rpc("booking_advisor.dashboard", date=str(day), company=company, department=dept.name,
                       therapist=therapist, days=7)
        self.assertEqual(len(overview["trend"]), 7)
        self.assertEqual(overview["trend"][-1]["pending"],1)
        self.assertEqual(overview["staff"][0]["busy_minutes"],planning["duration"])
        self.assertNotIn(task, str(overview))
        self.assertNotIn(order, str(overview))
        self.assertFalse(post("booking_advisor.wait_alerts", keyword=order)["matches"])
        self.assertEqual(self._counts()["booking"], awaiting - 1)
        self._verify_progress(key, order, reserved=1, completed=0, physician=doctor.user_id)
        frappe.set_user(lead)
        receipt = rpc("dispatch_console.get_booking_handoff", name=order)
        self.assertEqual(receipt["booking_stage"], "reserved")
        self.assertNotIn(task, str(receipt))
        scoped = rpc("booking_advisor.dashboard", date=str(day), company=company, department=dept.name)
        self.assertNotIn(order, str(scoped))
        with self.assertRaises(frappe.PermissionError):
            rpc("booking_advisor.dashboard", date=str(day), company=company, department=other_dept.name)
        occupied = next(r for r in rpc("dispatch_console.people", name=order, team=team, effective_from=effective)
                            if r["value"] == therapist)
        self.assertIsNone(occupied["first_gap"])
        self.assertEqual(occupied["availability"], "frequency")
        self.assertEqual(occupied["visible_booked_minutes"], 0)
        self.assertNotIn(task, str(occupied))
        from rehab.dispatch_availability import _conflicts
        from frappe.utils import get_datetime

        other_patient = frappe.db.get_value("Therapy Session", sample["name"], "patient")
        self.assertNotEqual(other_patient, patient)
        start, finish = get_datetime(selected["starts_at"]), get_datetime(selected["ends_at"])
        conflicts = _conflicts(frappe._dict(patient=other_patient, company=company),
                               [therapist, lead], start, finish)
        self.assertIn((start, finish), conflicts[therapist])
        self.assertEqual(conflicts[lead], [])
        frappe.set_user(nurse.user_id)

        self.assertEqual([r["name"] for r in rpc("booking_console.day", date=str(day), department=dept.name)["records"]], [task])
        self.assertEqual([r["name"] for r in rpc("booking_console.day", date=str(day), patient=patient, company=company)["records"]], [task])
        appointment_detail = rpc("therapy_scheduling.get_task", name=task)
        self.assertTrue(appointment_detail["capabilities"]["can_reschedule"])
        self.assertFalse(appointment_detail["can_read_events"])
        self.assertEqual(appointment_detail["events"], [])
        original = post_fields("schedule_change_api.get_options", name=task)
        self.assertEqual([e["name"] for e in original["episodes"]], [episode["name"]])
        self.assertTrue(original["can_manage"])
        frappe.db.savepoint("cancel_booking")
        try:
            cancel = dict(action="Cancel", name=task, expected_modified=str(original["task"]["modified"]),
                          episode=episode["name"], next_step="Replan")
            check = post_fields("schedule_change_api.preview", **cancel)
            args = dict(**cancel, preview_token=check["preview_token"], request_id=str(uuid4()),
                        reason="隔离站取消验收", acknowledged=1, targets_confirmed=1)
            self.assertFalse(post_fields("schedule_change_api.confirm", **args)["billing_created"])
            self.assertTrue(post_fields("schedule_change_api.confirm", **args)["recovered"])
            self.assertEqual(frappe.db.get_value("Rehab Treatment Task", task, "status"), "Cancelled")
            self.assertEqual(rpc("booking_console.pending_orders", keyword=order, stage="first")["total"], 1)
            frappe.set_user(doctor.user_id)
            record = next(r for r in rpc("doctor_workstation.get_context", key=key)["records"] if r["name"] == order)
            self.assertEqual(record["progress"], dict(planned=1, reserved=0, completed=0, remaining=1))
            if not frappe.has_permission("Therapy Session", "read"):
                self._verify_progress(key,order,reserved=0,completed=0)
        finally:
            frappe.db.rollback(save_point="cancel_booking")
            frappe.set_user(nurse.user_id)
        proposal = dict(
            action="Reschedule", name=task, expected_modified=str(original["task"]["modified"]),
            episode=episode["name"], starts_at=selected["starts_at"], ends_at=selected["ends_at"],
            room=room, therapy_team=team, equipment_list=[], collaborators=[], booking_mode="Advance",
        )
        with self.assertRaisesRegex(frappe.ValidationError, "原预约相同"):
            post_fields("schedule_change_api.preview", **proposal)
        selected = slots["slots"][-1]
        proposal.update(starts_at=selected["starts_at"], ends_at=selected["ends_at"])
        move = post_fields("schedule_change_api.preview", **proposal)
        confirm = dict(**proposal, preview_token=move["preview_token"], request_id=str(uuid4()),
                       reason="隔离站改约验收", acknowledged=1, targets_confirmed=1)
        moved = post_fields("schedule_change_api.confirm", **confirm)
        self.assertEqual(moved["task"], task)
        self.assertFalse(moved["billing_created"])
        self.assertTrue(post_fields("schedule_change_api.confirm", **confirm)["recovered"])
        receipt = post_fields("schedule_change_api.recover", request_id=confirm["request_id"])
        self.assertEqual(receipt["change"], moved["change"])
        with self.assertRaises(frappe.PermissionError):
            post_fields("patient_episode_api.get_episode", name=episode["name"])
        with self.assertRaises(frappe.PermissionError):
            rpc("therapist_console.detail", name=task)
        with self.assertRaises(frappe.PermissionError):
            post_fields("transfer_api.get_options", name=task)
        with self.assertRaises(frappe.TimestampMismatchError):
            post_fields("schedule_change_api.confirm", **{**confirm, "request_id": str(uuid4())})
        with self.assertRaisesRegex(frappe.ValidationError, "不同变更内容"):
            post_fields("schedule_change_api.confirm", **{**confirm, "reason": "另一项申请"})
        self.assertEqual(str(frappe.db.get_value("Rehab Treatment Task", task, "starts_at")), selected["starts_at"])
        changed_slots = post("booking_console.slots", name=order, date=str(day), room=room, task=task)
        self.assertIn(values["starts_at"], [s["starts_at"] for s in changed_slots["slots"]])
        self.assertEqual(self._counts()["booking"], awaiting - 1)
        frappe.set_user(lead)
        self.assertEqual(self._counts()["dispatch"], 0)
        own_day = rpc("booking_console.day", date=str(day))
        self.assertEqual([r["key"] for r in own_day["rows"]], [therapist])
        self.assertEqual(own_day["records"], [])  # Shift visibility does not grant native patient task access.
        frappe.set_user(other_lead)
        self.assertEqual(self._counts()["dispatch"], 0)
        self.assertEqual(rpc("dispatch_console.get_orders", keyword=order, view="all")["total"], 0)
        self.assertEqual(quality_board(company=company)["rows"], [])
        with self.assertRaises(frappe.PermissionError):
            rpc("order_quality.get_board", **quality_filters)
        self.assertEqual(rpc("booking_console.day", date=str(day))["rows"], [])
        for endpoint, args in (
            ("dispatch_console.get_detail", dict(name=order)),
            ("dispatch_console.get_booking_handoff", dict(name=order)),
            ("dispatch_console.get_orders", dict(department=dept.name)),
            ("booking_console.day", dict(date=str(day), department=dept.name)),
            ("therapy_scheduling.get_task", dict(name=task)),
        ):
            with self.assertRaises(frappe.PermissionError, msg=endpoint):
                rpc(endpoint, **args)

        frappe.set_user(therapist)
        tasks = rpc("therapist_console.queue", date=str(day), scope="mine")["data"]

        self.assertEqual([t["name"] for t in tasks], [task])
        detail = rpc("therapist_console.detail", name=task)

        self.assertFalse(detail["can_arrive"])
        session = self._execute_appointment(task, patient, episode, key, label, selected, doctor.user_id)
        self._verify_progress(key, order, reserved=0, completed=1, physician=doctor.user_id)
        previous_actor=frappe.session.user
        frappe.set_user(doctor.user_id)
        if "Physician" not in frappe.get_roles():
            with self.assertRaises(frappe.PermissionError):
                rpc("physician_chart.references", patient=patient, key=key, kind="session")
            frappe.set_user("Administrator")
            frappe.get_doc("User", doctor.user_id).add_roles("Physician")
            frappe.clear_cache(user=doctor.user_id)
            frappe.set_user(doctor.user_id)
        cited_sessions = rpc("physician_chart.references", patient=patient, key=key, kind="session")["rows"]
        if not cited_sessions:
            # Native physician access may be owner-only. Share this single synthetic test session.
            from frappe.share import add as share
            frappe.set_user("Administrator")
            share("Therapy Session", session, doctor.user_id, read=1, notify=0)
            frappe.set_user(doctor.user_id)
            cited_sessions = rpc("physician_chart.references", patient=patient, key=key, kind="session")["rows"]
        self.assertIn(session, [r["name"] for r in cited_sessions])
        tracking = rpc("doctor_pathway.tracking", patient=patient, key=key, name=order)
        self.assertEqual([r["name"] for r in tracking["sessions"]], [session])
        # Check the final report is associated before closing the same course.
        self.assertIsNone(tracking["tasks"])
        frappe.set_user("Administrator")
        unrestricted = rpc("doctor_pathway.tracking", patient=patient, key=key, name=order)
        self.assertIn(task, [r["name"] for r in unrestricted["tasks"]])
        self.assertTrue(unrestricted["assignments"])
        timeline = rpc("course_journey.timeline", **path)["events"]
        self.assertIn(task, [e["ref"] for e in timeline if e["action"] == "Booking"])
        self.assertTrue(any(e["action"] == "Assignment" for e in timeline))
        frappe.set_user(doctor.user_id)
        scope = dict(patient=patient, encounter=key, episode=episode["name"])

        def outcome(action, **values):
            return post(
                "patient_outcome_console.apply",
                **scope,
                action=action,
                confirmed=True,
                request=str(uuid4()),
                **values,
            )

        with self.assertRaises(frappe.ValidationError):
            rpc("outpatient_followup.workspace", **scope)
        actor_before_check = frappe.session.user
        frappe.set_user("Administrator")
        try:
            report = rpc("department_quality.get_flow", company=company, department=dept.name)
            self.assertEqual(report["stages"]["review"]["state"], "ok")
            self.assertGreaterEqual(sum(d["counts"]["pending"] for d in report["stages"]["billing"]["data"]), 1)
        finally:
            frappe.set_user(actor_before_check)
        check = rpc("course_closure.preview", **scope)
        self.assertFalse(check["ready"])
        self.assertTrue(check["required"])
        self.assertEqual({issue["code"] for issue in check["issues"]}, {"final", "summary"})
        with self.assertRaises(frappe.PermissionError):
            rpc("course_closure.preview", **dict(scope, patient=patient + "-other"))
        assessment = evaluate_goal("Final")
        outcome("link_assessment", name=base)
        self.assertEqual(rpc("doctor_pathway.workspace", **path)["finals"], [assessment["name"]])
        report = rpc("course_closure.final_result", **path, assessment=assessment["name"])
        self.assertEqual(report["goals"][0]["reading"]["actual"], 0)
        with self.assertRaises(frappe.PermissionError):
            rpc("course_closure.final_result", **path, assessment=interim["name"])
        facts = rpc("course_closure.facts", **scope, assessment=assessment["name"])
        self.assertEqual([item["name"] for item in facts["sessions"]], [session])
        with self.assertRaisesRegex(frappe.ValidationError, "已变化"):
            outcome("save_summary", title="过期引用", summary={},reference=dict(name=assessment["name"],stamp="old"))
        summary = outcome(
            "save_summary",
            title="隔离小结",
            reference=dict(name=assessment["name"],stamp=facts["stamp"]),
            summary={
                "assessment": "末评",
                "goals": "目标",
                "treatment": "经过",
                "outcome": "疗效",
                "followup": "门诊安排",
            },
        )
        self.assertEqual(summary["payload"]["sources"][0]["name"], assessment["name"])
        self.assertEqual([i["code"] for i in rpc("course_closure.preview", **scope)["issues"]],["summary"])
        outcome("archive_summary", name=summary["name"], revision=summary["revision"])
        latest = rpc("doctor_pathway.workspace", **path)
        self.assertIn(assessment["name"], latest["closure"]["assessments"])
        self.assertEqual(latest["closure"]["summaries"][0]["followup"], "门诊安排")
        ready = rpc("course_closure.preview", **scope)
        self.assertTrue(ready["ready"])
        with self.assertRaisesRegex(frappe.ValidationError, "重新确认"):
            outcome("close",reason="核对资料变化",expected=ready["modified"],stamp="old")
        outcome("close", reason="隔离结案", expected=latest["episodes"][0]["modified"],stamp=ready["stamp"])
        closed = rpc("doctor_pathway.workspace", **path)
        self.assertFalse(closed["editable"])
        self.assertEqual(closed["episodes"][0]["status"], "Closed")
        prior_api = "patient_course_console.predecessors"
        create_api = "patient_course_console.create"
        self.assertTrue(rpc("patient_outcome_console.workspace", **scope)["can_continue"])
        for encounter in (key, followup["key"]):
            frappe.db.savepoint("next_course")
            try:
                target = dict(patient=patient, encounter_key=encounter)
                options = rpc(prior_api, **target)
                prior = next(r for r in options["rows"] if r["name"] == episode["name"])
                self.assertEqual(prior["encounter_key"], key)
                self.assertNotIn("indication", prior)
                new = dict(**target, request=str(uuid4()), title="延续疗程", team=team,
                           starts_on=str(day), ends_on=str(day + timedelta(days=7)), indication="单独制定指征",
                           predecessor=prior["name"], previous_modified=str(prior["modified"]), confirmed=True)
                with self.assertRaisesRegex(frappe.ValidationError, "确认"):
                    post(create_api, **dict(new, confirmed=False))
                with self.assertRaises(frappe.TimestampMismatchError):
                    post(create_api, **dict(new, previous_modified="old"))
                with self.assertRaisesRegex(frappe.ValidationError, "结案日"):
                    post(create_api, **dict(new, starts_on=str(now.date() - timedelta(days=2))))
                with self.assertRaises(frappe.PermissionError):
                    rpc(prior_api, **dict(target, patient=patient + "-wrong"))
                child = post(create_api, **new)
                self.assertEqual(child["predecessor"], prior["name"])
                self.assertEqual(post(create_api, **new)["name"], child["name"])
                self.assertFalse(rpc("patient_outcome_console.workspace", **scope)["can_continue"])
                new_view = rpc("doctor_pathway.workspace", patient=patient, key=encounter, episode=child["name"])
                self.assertEqual(new_view["goals"], [])
                self.assertEqual(new_view["plans"], [])
                self.assertEqual(new_view["closure"], {"assessments": [], "summaries": []})
                other = followup["key"] if encounter == key else key
                self.assertNotIn(prior["name"], [r["name"] for r in rpc(
                    prior_api, patient=patient, encounter_key=other)["rows"]])
                with self.assertRaisesRegex(frappe.ValidationError, "已建立下一疗程"):
                    post(create_api, **dict(new, encounter_key=other, request=str(uuid4())))
            finally:
                frappe.db.rollback(save_point="next_course")
        self._outpatient_cycle(scope)
        journey = rpc("course_journey.timeline", **path)
        self.assertIn("tasks", journey["limited"])
        events = journey["events"]
        self.assertNotIn(task, [e["ref"] for e in events])
        self.assertEqual([e["ref"] for e in events if e["action"] == "Session"], [session])
        self.assertEqual([e["ref"] for e in events if e["ref"] == base], [base])
        self.assertTrue(
            {
                "Opened",
                "Initial",
                "Interim",
                "Final",
                "Evaluated",
                "Order",
                "Submitted",
                "Review Approved",
                "Superseded",
                "Summary",
                "Closed",
            }
            <= {e["action"] for e in events}
        )
        self.assertEqual([e["at"] for e in events], sorted([e["at"] for e in events], reverse=True))
        with self.assertRaises(frappe.PermissionError):
            rpc("course_journey.timeline", **dict(path, key=followup["key"]))
        from rehab.assessment_history_sources import read as read_report
        read_report(assessment["name"])
        from rehab.assessment_context import validate_time
        with self.assertRaises(frappe.ValidationError):
            validate_time(frappe.get_doc("Rehab Assessment Task",assessment["name"]),require=True,writing=True)
        with self.assertRaises(frappe.PermissionError):
            rpc("doctor_pathway.tracking", patient=patient, key=followup["key"], name=order)
        frappe.set_user(previous_actor)
        self._operations_grant()
        self.assertFalse(rpc("workstation_summary.get_summary")["can_view_order_quality"])
        with self.assertRaises(frappe.PermissionError):
            rpc("order_quality.options")
        with self.assertRaises(frappe.PermissionError):
            rpc("order_quality.get_board", **quality_filters)
        stats = rpc("workstation_summary.get_operations", company=company, department=dept.name, days="7")
        self.assertEqual(set(stats), {
            "company", "department", "start", "end", "as_of", "timezone", "patients", "encounters",
            "executions", "outpatient", "inpatient", "trend",
        })
        self.assertEqual([stats[k] for k in ("patients", "encounters", "executions", "outpatient", "inpatient")],
                         [1, 1, 1, 1, 0])
        self.assertEqual(len(stats["trend"]), 7)
        self.assertEqual(stats["trend"][-1], dict(date=str(day), count=1))
        self.assertEqual(sum(r["count"] for r in stats["trend"]), 1)
        with self.assertRaises(frappe.PermissionError):
            rpc("department_quality.get_board", company=company, department=dept.name)
        flow_api = "department_quality.get_flow"
        with self.assertRaises(frappe.PermissionError):
            rpc(flow_api, company=company, department=dept.name)
        frappe.set_user("Administrator")
        flow = rpc(flow_api, company=company, department=dept.name)
        self.assertEqual(frappe.local.response_headers["Cache-Control"], "private, no-store")
        self.assertEqual(flow["end"], str(day))
        self.assertEqual(len(flow["stages"]), 15)
        for key_name, stage in flow["stages"].items():
            if key_name=="chart" and stage["state"]=="restricted":
                self.assertEqual(stage, {"state":"restricted"})
                continue
            self.assertEqual(stage["state"], "ok", (key_name,stage["state"]))
            self.assertEqual(len(stage["data"]), 7)
        for area, bucket in (
            ("outpatient", "linked"), ("baseline", "assessed"), ("planning", "planned"),
            ("execution", "submitted"), ("arrival", "arrived"), ("booking", "completed"), ("closure", "closed"),
            ("outcome", "documented"), ("outpatientContact", "contacted"),
        ):
            self.assertGreaterEqual(sum(d["counts"][bucket] for d in flow["stages"][area]["data"]), 1, area)
        for secret in (patient, task, session, order, key, doctor.user_id, episode["name"], "events_json"):
            self.assertNotIn(secret, json.dumps(flow, ensure_ascii=False))
        dashboard = rpc("department_quality.get_board", company=company, department=dept.name)
        for source in ("orders", "workload", "outcomes", "outpatient", "inpatient"):
            self.assertEqual(dashboard[source]["state"], "ok", source)
        self.assertGreaterEqual(dashboard["orders"]["data"]["completed"], 1)
        self.assertEqual(dashboard["workload"]["data"]["executions"], 1)
        self.assertEqual(dashboard["outpatient"]["data"]["completed"], 1)
        self.assertEqual(len(dashboard["outcomes"]["data"]["scales"]), 1)
        self.assertEqual(dashboard["outcomes"]["data"]["unmatched"], 0)
        # A contact made in advance must still count on its due day.
        frappe.db.savepoint("early_completed")
        frappe.db.set_value("Rehab Outpatient Followup", {"episode": scope["episode"]},
                            "modified", str(day - timedelta(days=9)), update_modified=False)
        early = rpc("department_quality.get_board", company=company, department=dept.name)
        self.assertEqual(early["outpatient"], dashboard["outpatient"])
        frappe.db.rollback(save_point="early_completed")
        for blocked in (order, task, patient, key, scope["episode"], doctor.user_id, "events_json"):
            self.assertNotIn(blocked, json.dumps(dashboard, ensure_ascii=False))
        self.assertEqual(frappe.local.response_headers["Cache-Control"], "private, no-store")
        frappe.set_user(lead)
        self._operations_grant()
        self.assertEqual(rpc("workstation_summary.operations_options")["departments"], [dept.name])
        dashboard = rpc("department_quality.get_board", company=company, department=dept.name)
        self.assertEqual(dashboard["orders"]["state"], "ok")
        self.assertEqual(dashboard["workload"], {"state": "restricted"})
        flow = rpc(flow_api, company=company, department=dept.name, days="14")
        self.assertEqual(flow["stages"]["orders"]["state"], "ok")
        self.assertEqual(flow["stages"]["billing"], {"state": "restricted"})
        self.assertEqual(len(flow["stages"]["orders"]["data"]), 14)
        with self.assertRaises(frappe.PermissionError):
            rpc(flow_api, company=company, department=other_dept.name)
        with self.assertRaises(frappe.ValidationError):
            rpc(flow_api, company=company, department=dept.name, days=90)
        with self.assertRaises(frappe.PermissionError):
            rpc("department_quality.get_board", company=company, department=other_dept.name)
        with self.assertRaises(frappe.ValidationError):
            rpc("department_quality.get_board", company=company, department=dept.name, days=90)
        report = quality_board(**quality_filters, project=checked["project"])
        finished_row = next(r for r in report["rows"] if r["name"] == order)
        self.assertEqual(finished_row["completed"], 1)
        self.assertNotIn("unassigned", finished_row["flags"])
        self.assertEqual(len(report["analysis"]["trend"]), 7)
        self.assertEqual(
            sum(p["total"] for p in report["analysis"]["projects"]), len(report["rows"])
        )
        from rehab import order_quality

        with patch(
            "rehab.operations_v13_store.in_scope", side_effect=lambda _, dt, value: dt == "Company"
        ):
            self.assertFalse(order_quality._can_analyze(company, "", report["rows"]))
        with patch(
            "rehab.dispatch_console._classified_orders",
            side_effect=order_quality.dispatch.QualityLimitExceeded,
        ):
            self.assertEqual(quality_board(**quality_filters), {"limit_exceeded": True})

        with self.assertRaises(frappe.PermissionError):
            rpc("workstation_summary.get_operations", company=company, department=other_dept.name)
        with patch("rehab.role_scope.limits_for",return_value=[dict(company=company,departments=[other_dept.name])]):
            with self.assertRaises(frappe.PermissionError):
                rpc("workstation_summary.get_operations",company=company,department=dept.name)
            self.assertIsNone(quality_board(**quality_filters)["analysis"])
        frappe.set_user("Administrator")
        self._verify_course_session(patient, key, episode["name"], order, session)
        self._check_cashier_cycle(session)
        if via_consult:
            self.assertNotEqual(key, original_key)
            self.assertFalse(
                frappe.db.exists("Rehab Order", {"patient_encounter": original_key[3:]})
            )
            for actor, box in ((referrer, "sent"), (doctor.user_id, "received")):
                frappe.set_user(actor)
                record = post("consult_console.detail", name=referral, box=box)
                self.assertEqual(
                    (record["patient"], record["key"], record["status"]),
                    (patient, original_key, "Feedback"),
                )
                self.assertEqual(record["feedback"]["outcome"], "Suitable")
            with self.assertRaises(frappe.PermissionError):
                rpc("doctor_workstation.get_context", key=original_key)

    def _verify_progress(self, key, order, reserved, completed, physician=None):
        from rehab import charge_access as access
        from rehab import doctor_workstation as station

        actor = frappe.session.user
        try:
            frappe.set_user("Administrator")
            def progress():
                rows = rpc("doctor_workstation.get_context", key=key)["records"]
                entry = next(row for row in rows if row["name"] == order)
                if entry["progress"] is None:
                    self.assertIsNone(entry.get("execution_stage"))
                elif completed:
                    self.assertEqual(entry["execution_stage"], "Completed")
                elif reserved:
                    self.assertEqual(entry["execution_stage"], "Scheduled")
                return entry["progress"]

            with patch.object(station, "identities", wraps=station.identities) as lookups:
                self.assertEqual(progress(), dict(planned=1, reserved=reserved, completed=completed,
                                                  remaining=1-reserved-completed))
                self.assertEqual([call.args for call in lookups.call_args_list].count(()), 1)
            query = access.query
            def hide_source(doctype, **kwargs):
                if doctype == hidden:
                    return []
                return query(doctype, **kwargs)

            if physician:
                from rehab import plan_progress, plan_execution
                from types import SimpleNamespace

                visit = station.source(key)
                plan = SimpleNamespace(
                    patient=visit.patient,
                    company=visit.company,
                    encounter_key=key,
                    content_json=json.dumps(
                        {
                            "items": [
                                dict(
                                    therapy_type=frappe.db.get_value(
                                        "Rehab Order", order, "therapy_type"
                                    ),
                                    sessions=1,
                                    ends_on=frappe.utils.today(),
                                )
                            ]
                        }
                    ),
                )

                def projected():
                    with patch.object(
                        plan_execution, "_links", return_value=[dict(line=1, order=order)]
                    ):
                        return plan_progress._rows(plan, visit)[0]

                actual = projected()
                sources = station._progress_sources

                def missing_sessions(dt, *args):
                    if dt == "Therapy Session":
                        raise frappe.PermissionError()
                    return sources(dt, *args)

                with patch.object(station, "_progress_sources", side_effect=missing_sessions):
                    partial = projected()
                    self.assertEqual(partial["state"], "incomplete")
                    self.assertEqual(partial["booked"], reserved)
                    self.assertNotIn("progress", partial)
                self.assertEqual(actual["progress"]["booked"], reserved)
                self.assertEqual(actual["progress"]["completed"], completed)
                for hidden in (
                    ["Rehab Treatment Task", "Therapy Session"]
                    if completed
                    else ["Rehab Treatment Task"]
                ):
                    with patch.object(access, "query", hide_source):
                        self.assertIsNone(progress())
                        self.assertEqual(projected()["state"], "incomplete")
                frappe.set_user(physician)
                # The treating prescriber sees counts but not another practitioner's task.
                self.assertEqual(progress(), dict(planned=1, reserved=reserved, completed=completed,
                                                  remaining=1-reserved-completed))
                trace = rpc("doctor_pathway.tracking", patient=visit.patient, key=key, name=order)
                self.assertIsNone(trace["tasks"])
                self.assertEqual(trace["summary"]["booked"], reserved)
                self.assertEqual(trace["summary"]["submitted"], completed)
                self.assertNotIn("assigned_to", str(trace["summary"]))
                with patch.object(station, "identities", return_value=[]):
                    self.assertIsNone(progress())
            else:
                fields = access.fields
                def restricted(doctype, names, *args, **kwargs):
                    if doctype == "Therapy Session":
                        return []
                    return fields(doctype, names, *args, **kwargs)
                with patch.object(access, "fields", restricted):
                    self.assertIsNone(progress())
        finally:
            frappe.set_user(actor)

    def _two_day_booking(self, order, first, therapist, room, team):
        from copy import deepcopy
        from datetime import timedelta
        from rehab import therapy_bookings

        slot = post("booking_console.slots", name=order, date=str(first), room=room)["slots"][0]
        course = dict(
            plan=dict(rehab_order=order, assigned_to=therapist, room=room, therapy_team=team,
                      risk_acknowledged=1, equipment_list=[], collaborators=[]),
            start_date=str(first), end_date=str(first + timedelta(days=1)),
            starts_at=slot["starts_at"][11:16], ends_at=slot["ends_at"][11:16],
            weekdays=list(range(7)), count=2, skip_conflicts=False,
        )
        search = dict(name=order, date=str(first), days=7, period="am", room=room)
        proposed = post("booking_advisor.suggest", **search)
        self.assertEqual(proposed["last"], course["end_date"])
        self.assertEqual([r["starts_at"][:10] for r in proposed["choices"]],
                         [str(first), course["end_date"]], proposed)
        self.assertEqual(proposed["choices"][0]["starts_at"], slot["starts_at"])
        self.assertTrue(all(r["assigned_to"] == therapist and r["room"] == room for r in proposed["choices"]))
        self.assertFalse(post("booking_advisor.suggest", **dict(search, room="outside-scope"))["choices"])
        with self.assertRaises(frappe.ValidationError):
            post("booking_advisor.suggest", **dict(search, days=8))
        self.assertFalse(frappe.db.exists("Rehab Treatment Task", {"rehab_order": order}))
        report = post("booking_console.preview_course", **deepcopy(course))
        self.assertEqual(report["available"], 2, report)
        cmd = dict(course=course, preview_token=report["preview_token"], request_id=str(uuid4()))
        create = therapy_bookings.create_task

        def conflict(plan, period, *args, **kwargs):
            if period["starts_at"].startswith(course["end_date"]):
                frappe.throw("模拟第二个时段被占用")
            return create(plan, period, *args, **kwargs)

        with patch.object(therapy_bookings, "create_task", side_effect=conflict):
            with self.assertRaisesRegex(frappe.ValidationError, "第二个时段"):
                post("booking_console.confirm_course", **deepcopy(cmd))
        for dt in ("Rehab Booking Series", "Rehab Treatment Task"):
            self.assertFalse(frappe.db.exists(dt, {"rehab_order": order}))
        result = post("booking_console.confirm_course", **deepcopy(cmd))
        self.assertEqual(len(set(result["tasks"])), 2)
        self.assertTrue(post("booking_console.confirm_course", **deepcopy(cmd))["reused"])
        self.assertEqual(frappe.db.count("Rehab Treatment Task", {"rehab_order": order}), 2)

    def _booking_course(self, values, day, lead):
        from datetime import timedelta
        from copy import deepcopy

        order = values["rehab_order"]
        nurse = frappe.session.user
        wait = dict(name=order, action="join", date=str(day), request_id=str(uuid4()))
        course = dict(
            plan={key: value for key, value in values.items()
                  if key not in ("starts_at", "ends_at", "request_id")},
            start_date=str(day), end_date=str(day + timedelta(days=1)),
            starts_at=values["starts_at"][11:16], ends_at=values["ends_at"][11:16],
            weekdays=list(range(7)), count=2, skip_conflicts=False,
        )
        frappe.set_user(lead)
        with self.assertRaises(frappe.PermissionError):
            post("booking_advisor.suggest", name=order, date=str(day))
        with self.assertRaises(frappe.PermissionError):
            post("booking_advisor.wait_alerts", keyword=order)
        for endpoint, body in (("change_wait", wait), ("preview_course", course)):
            with self.assertRaises(frappe.PermissionError):
                post("booking_console." + endpoint, **deepcopy(body))
        frappe.set_user(nurse)

        def waiting():
            return rpc("booking_console.pending_orders", keyword=order, stage="waiting")
        def preview(**extra):
            return post("booking_console.preview_course", **{**deepcopy(course), **extra})

        self.assertFalse(post("booking_console.change_wait", **wait)["reused"])
        self.assertTrue(post("booking_console.change_wait", **wait)["reused"])
        result = waiting()
        self.assertEqual(result["waiting_count"], 1)
        self.assertEqual(result["data"][0]["counts"]["remaining"], 1)
        old = result["data"][0]["wait"]["name"]
        matches = post("booking_advisor.wait_alerts", keyword=order)["matches"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["wait"], old)
        self.assertEqual(matches[0]["slot"]["starts_at"], values["starts_at"])
        self.assertEqual(matches[0]["slot"]["room"], values["room"])
        self.assertNotIn("clinical_notes", str(matches))
        self.assertFalse(post("booking_advisor.wait_alerts", keyword=order, therapist="unassigned")["matches"])
        post("booking_console.change_wait", name=order, action="withdraw", wait=old)
        self.assertEqual(waiting()["total"], 0)
        self.assertFalse(post("booking_advisor.wait_alerts", keyword=order)["matches"])
        with self.assertRaises(frappe.ValidationError):
            post("booking_console.change_wait", **wait)
        post("booking_console.change_wait", **dict(wait, request_id=str(uuid4())))
        with self.assertRaises(frappe.ValidationError):
            post("booking_console.change_wait", name=order, action="withdraw", wait=old)
        self.assertFalse(frappe.db.exists("Rehab Treatment Task", {"rehab_order": order}))

        frappe.db.savepoint("course_preview")
        try:
            report = preview()
            self.assertEqual(report["available"], 1, report)
            self.assertFalse(report["can_confirm"])
            self.assertIn("剩余", report["rows"][1]["reason"])
            self.assertFalse(preview(ends_at="19:59")["available"])
            course["skip_conflicts"] = True
            cmd = dict(course=course, preview_token=report["preview_token"], request_id=str(uuid4()))
            with self.assertRaises(frappe.TimestampMismatchError):
                post("booking_console.confirm_course", **deepcopy(cmd))
            cmd["preview_token"] = preview()["preview_token"]
            receipt = post("booking_console.confirm_course", **deepcopy(cmd))
            self.assertEqual((receipt["created"], len(receipt["skipped"])), (1, 1))
            self.assertTrue(post("booking_console.confirm_course", **deepcopy(cmd))["reused"])
            self.assertEqual(waiting()["total"], 0)
            self.assertEqual(frappe.db.count("Rehab Treatment Task", {"rehab_order":order}), 1)
        finally:
            frappe.db.rollback(save_point="course_preview")
        self.assertEqual(waiting()["total"], 1)

    def _fixed_slots(self, project, company, department, order, day, team, room, lead, effective, duration, therapist):
        from datetime import datetime, time, timedelta

        nurse = frappe.session.user
        first = datetime.combine(day, time(9, 5))
        last = first + timedelta(minutes=duration)
        frappe.db.savepoint("fixed_calendar")
        try:
            frappe.set_user("Administrator")
            doc = frappe.get_doc("Therapy Type", project)
            doc.rehab_fixed_slots_only = 1
            doc.set("rehab_fixed_slots", [dict(
                enabled=1, company=company, department=department, weekday=day.weekday(),
                valid_from=day, valid_to=day, starts_at=str(first.time()), ends_at=str(last.time()),
            )])
            doc.save()
            frappe.set_user(lead)
            person = next(r for r in rpc("dispatch_console.people", name=order, team=team, effective_from=effective)
                            if r["value"] == therapist)
            self.assertEqual(person["first_gap"], str(first))
            with patch("rehab.roster_absence.calendar", return_value={
                (company, person["value"]): [dict(start=first, end=last, name="private-leave")],
            }):
                busy = next(r for r in rpc("dispatch_console.people", name=order, team=team, effective_from=effective)
                            if r["value"] == therapist)
                self.assertIsNone(busy["first_gap"])
                self.assertEqual(busy["availability"], "occupied")
                self.assertNotIn("private-leave", str(busy))
            frappe.set_user(nurse)
            slots = post("booking_console.slots", name=order, date=str(day), room=room)
            self.assertEqual([r["starts_at"] for r in slots["slots"]], [str(first)])
            search = dict(name=order, date=str(day), room=room)
            self.assertEqual([r["starts_at"] for r in post("booking_advisor.suggest", **search)["choices"]], [str(first)])
            self.assertFalse(post("booking_advisor.suggest", **search, period="pm")["choices"])
            other = post("booking_console.slots", name=order, date=str(day), room=room, at=effective)
            self.assertEqual(other["slots"], [])
        finally:
            frappe.db.rollback(save_point="fixed_calendar")
            frappe.set_user(nurse)

    def _plan_templates(self, key, reviewer, preset, pref, first_args):
        actor = frappe.session.user

        def change(action, **fields):
            return post(
                "plan_presets.change", key=key, action=action, request_id=str(uuid4()), **fields
            )

        def directory():
            rows = rpc("plan_presets.listing", key=key)["rows"]
            return {r["id"]: r for r in rows}

        def try_plan(ref):
            return post(
                "doctor_pathway.change", **dict(first_args, request=str(uuid4()), preset=ref)
            )

        self.assertTrue(directory()[preset["id"]]["own"])
        change("favorite", ref=preset, favorite=True)
        self.assertTrue(directory()[preset["id"]]["favorite"])
        with self.assertRaises(frappe.ValidationError):
            change(
                "save",
                scope="personal",
                title="禁止复制",
                body=dict(pref["body"], patient="must-not-copy"),
            )
        shared = change("save", scope="department", title="科室安排", body=pref["body"])
        self.assertEqual(directory()[shared["id"]]["status"], "pending")
        with self.assertRaises(frappe.PermissionError):
            change("approve", ref=shared, note="不能自审")
        with self.assertRaises(frappe.ValidationError):
            try_plan(shared)
        frappe.set_user(reviewer)
        self.assertNotIn(preset["id"], directory())
        with self.assertRaises(frappe.PermissionError):
            change("favorite", ref=preset, favorite=True)
        self.assertTrue(directory()[shared["id"]]["reviewable"])
        change("return", ref=shared, note="核对")
        frappe.set_user(actor)
        amended = change(
            "save", scope="department", title="科室安排", body=pref["body"], ref=shared
        )
        self.assertEqual(amended["version"], 2)
        frappe.set_user(reviewer)
        with self.assertRaises(frappe.ValidationError):
            change("approve", ref=shared, note="旧版本")
        change("approve", ref=amended, note="已核对")
        frappe.set_user(actor)
        self.assertEqual(directory()[amended["id"]]["status"], "active")
        frappe.db.savepoint("applied_plan")
        try:
            created = try_plan(amended)
            state = rpc(
                "doctor_pathway.workspace",
                patient=first_args["patient"],
                key=key,
                episode=first_args["episode"],
            )
            copied = next(r for r in state["plans"] if r["name"] == created["name"])
            self.assertEqual(copied["content"]["preset_origin"]["version"], 2)
        finally:
            frappe.db.rollback(save_point="applied_plan")
        change("retire", ref=preset)
        self.assertNotIn(preset["id"], directory())
        with self.assertRaises(frappe.ValidationError):
            try_plan(preset)

    def _plan_cycle(self, path, treatment, reviewer):
        doctor = frappe.session.user

        def current():
            return next(
                p
                for p in rpc("doctor_pathway.workspace", **path)["plans"]
                if p["status"] != "Superseded"
            )

        def act(op, plan):
            params = dict(**path, action=op, name=plan["name"], modified=plan["modified"])
            view = rpc("plan_execution.preview", **params)
            args = dict(
                **params,
                token=view["token"],
                confirmed=True,
                request=str(uuid4()),
                note="隔离状态核对",
            )
            result = post("plan_execution.transition", **args)
            self.assertEqual(result, post("plan_execution.transition", **args))
            return result["status"]

        plan = current()
        self.assertEqual(plan["content"]["items"][0]["goal_ids"], plan["content"]["goals"])
        self.assertEqual(plan["content"]["items"][0]["schedule"]["period_limit"],1)
        self.assertEqual(plan["content"]["preset_origin"]["title"],"个人安排")
        ref = dict(plan=plan["name"], episode=path["episode"], line=1, modified=plan["modified"])

        def save(src, **schedule_changes):
            row = dict(treatment, plan_ref=src, overlap_reason="隔离测试不同范围")
            row["prescription"] = dict(treatment["prescription"], **schedule_changes)
            return post(
                "doctor_workstation.save_draft",
                key=path["key"],
                source_modified=rpc("doctor_workstation.get_context", key=path["key"])["context"][
                    "modified"
                ],
                items=[row],
                request_id=str(uuid4()),
            )

        def preview(draft):
            return post(
                "doctor_workstation.preview_submit", name=draft["name"], modified=draft["modified"]
            )

        def confirm(view):
            return post("doctor_workstation.confirm", token=view["token"], request_id=str(uuid4()))

        with self.assertRaises(frappe.PermissionError):
            save(dict(ref, episode="different"))
        with self.assertRaises(frappe.ValidationError):
            save(dict(ref, line=0))
        with self.assertRaises(frappe.ValidationError):
            preview(save(ref, period_days=7))
        draft = save(ref)
        view = preview(draft)
        frappe.set_user(reviewer)
        with self.assertRaises(frappe.PermissionError):
            act("pause", plan)
        frappe.set_user(doctor)
        self.assertEqual(act("pause", plan), "Suspended")
        with self.assertRaises(frappe.ValidationError):
            confirm(view)
        suspended = current()
        with self.assertRaises(frappe.ValidationError):
            save(dict(ref, modified=suspended["modified"]))
        self.assertEqual(act("resume", suspended), "Effective")
        ref["modified"] = current()["modified"]
        active = save(ref)
        result = confirm(preview(active))
        order = result["results"][0]["name"]
        self.assertTrue(
            frappe.db.exists(
                "Rehab Patient Episode Link",
                dict(episode=path["episode"], source_name=order, section="orders", status="Active"),
            )
        )
        origin = rpc("doctor_workstation.get_order", name=order, doctype="Rehab Order")[
            "opening_sources"
        ][0]
        self.assertEqual(origin["positions"], [1])
        self.assertEqual(origin["plans"][0]["name"], plan["name"])
        self.assertEqual(origin["plans"][0]["episode"], path["episode"])
        self.assertEqual(origin["plans"][0]["line"], 1)
        linked = current()
        self.assertEqual(linked["content"]["items"][0]["linked"]["name"], order)
        projection = dict(**path, name=linked["name"], modified=linked["modified"])
        item = rpc("plan_progress.view", **projection)["rows"][0]
        self.assertEqual(item["order"], order)
        reference = next(
            r
            for r in rpc("doctor_workstation.get_context", key=path["key"])["records"]
            if r["name"] == order
        )
        self.assertEqual(
            item["state"], "tracked" if reference["progress"] is not None else "incomplete"
        )
        frappe.set_user("Administrator")
        item = rpc("plan_progress.view", **projection)["rows"][0]
        self.assertEqual(item["state"], "tracked")
        self.assertEqual(item["progress"]["booked"], 0)
        frappe.set_user(doctor)
        with self.assertRaises(frappe.PermissionError):
            rpc("plan_progress.view", **dict(projection, patient="other"))
        with self.assertRaises(frappe.TimestampMismatchError):
            rpc("plan_progress.view", **dict(projection, modified="old"))
        with self.assertRaises(frappe.ValidationError):
            preview(save(ref))
        impact = rpc(
            "plan_execution.preview",
            **path,
            action="pause",
            name=linked["name"],
            modified=linked["modified"],
        )
        self.assertEqual(impact["orders"][0]["name"], order)
        before = frappe.db.get_value("Rehab Order", order, "status")
        frappe.db.savepoint("cycle_terminal")
        try:
            self.assertEqual(act("complete", linked), "Completed")
            with self.assertRaises(frappe.ValidationError):
                act("pause", current())
        finally:
            frappe.db.rollback(save_point="cycle_terminal")
        self.assertEqual(act("terminate", linked), "Exited")
        self.assertEqual(frappe.db.get_value("Rehab Order", order, "status"), before)
        self.assertIn("Plan Terminated", [e["action"] for e in current()["history"]])

    def _device_capture(self, name, therapist):
        from rehab import assessment_capture as cap
        from rehab.workbench_v15_tasks import encounter
        from rehab.assessment_rules import snapshot_from_task

        def read():
            return rpc("assessment_capture.status", name=name)

        self.assertFalse(read()["devices"])
        task = frappe.get_doc("Rehab Assessment Task", name)
        profile = snapshot_from_task(task)["scoring_profile"]
        frappe.set_user("Administrator")
        desk = frappe.get_doc(
            dict(doctype="Role", role_name="QA-" + uuid4().hex, desk_access=1)
        ).insert()
        gateway = (
            frappe.get_doc(
                dict(
                    doctype="User",
                    email=uuid4().hex + "@example.invalid",
                    first_name="隔离网关",
                    user_type="System User",
                    send_welcome_email=0,
                    roles=[dict(role=desk.name)],
                )
            )
            .insert()
            .name
        )
        frappe.get_doc(
            dict(
                doctype="Rehab Individual Authorization",
                account=gateway,
                function_key="Rehab Device Gateway",
                enabled=1,
                reason="隔离设备验收",
            )
        ).insert()
        device = frappe.get_doc(
            dict(
                doctype="Rehab Resource",
                resource_type="Equipment",
                name=uuid4().hex,
                resource_name="隔离测量设备",
                equipment_identifier=uuid4().hex,
                enabled=1,
                display_label="QA",
                company=task.company,
                department=task.department,
            )
        )
        device.db_insert()
        config = dict(
            device=device.name,
            identifier=device.equipment_identifier,
            company=task.company,
            department=task.department,
            template=task.assessment_template,
            firmware="test",
            protocol="demo-v1",
            gateway=gateway,
            approval="仅供隔离验收",
            profile_digest=profile["content_digest"],
            fields=[
                dict(
                    source="item",
                    unit="分",
                    label="合成分值",
                    min=0,
                    max=2,
                    idx=1,
                    parameter=task.responses[0].parameter,
                ),
                dict(source="raw", unit="u", label="合成测量", min=-1, max=5),
            ],
        )
        hooks = frappe.get_hooks

        def hook(key=None, *a, **kwargs):
            if key == cap.HOOK:
                return ["rehab.assessment_capture._isolated_verifier"]
            return hooks(key, *a, **kwargs)

        def action(op, view, rid=None):
            cfg = view["devices"][0] if op == "open" else {}
            return post(
                "assessment_capture.handle",
                name=name,
                action=op,
                confirmed=True,
                version=view["version"],
                device=cfg.get("value"),
                stamp=cfg.get("stamp"),
                reason="隔离验收",
                request_id=rid or str(uuid4()),
            )

        def begin():
            frappe.set_user(therapist)
            view = read()
            self.assertTrue(view["devices"], view.get("blocked"))
            action("open", view)
            current = read()["current"]
            self.assertEqual(current["status"], "open")
            return dict(
                session=current["session"],
                record_id=uuid4().hex,
                device=device.name,
                protocol="demo-v1",
                identifier=device.equipment_identifier,
                task=name,
                patient=task.patient,
                encounter=encounter(task),
                firmware="test",
                captured_at=current["opened"],
                measurements=dict(item=dict(unit="分", value=2), raw=dict(unit="u", value="0.25")),
            )

        def send(packet):
            return post("assessment_capture.receive", **packet)

        settings = frappe.conf.get("rehab_assessment_devices")
        try:
            frappe.conf.rehab_assessment_devices = [config]
            with (
                patch.object(frappe, "get_hooks", side_effect=hook),
                patch.object(
                    cap, "_isolated_verifier", create=True, side_effect=lambda d, s, r: r
                ) as verifier,
            ):
                packet = begin()
                opened = rpc("assessment_workbench_api.get_workspace", name=name)
                from datetime import timedelta

                with patch.object(
                    cap,
                    "now_datetime",
                    return_value=frappe.utils.now_datetime() + timedelta(minutes=16),
                ):
                    self.assertTrue(read()["blocked"])
                    frappe.set_user(gateway)
                    with self.assertRaises(frappe.ValidationError):
                        send(packet)
                frappe.set_user(therapist)
                self.assertEqual(opened["capture_status"], "open")
                with self.assertRaisesRegex(frappe.ValidationError, "设备采集"):
                    post_fields(
                        "assessment_workbench_api.save_draft",
                        name=name,
                        expected_modified=str(opened["task"]["modified"]),
                        responses=[dict(idx=1, answered=1, score=2)],
                    )
                with self.assertRaisesRegex(frappe.ValidationError, "设备采集"):
                    post(
                        "assessment_self.handle",
                        name=name,
                        version=opened["self_report"]["version"],
                        action="invite",
                        request_id=str(uuid4()),
                        confirmed=True,
                    )
                with self.assertRaises(frappe.PermissionError):
                    send(packet)
                frappe.set_user(gateway)
                with self.assertRaises(frappe.PermissionError):
                    read()
                verifier.side_effect = lambda d, s, r: []
                with self.assertRaises(frappe.PermissionError):
                    send(packet)
                verifier.side_effect = lambda d, s, r: r
                self.assertEqual(send(dict(packet, patient="wrong-patient"))["status"], "isolated")
                frappe.set_user(therapist)
                bad = read()
                self.assertNotIn("wrong-patient", json.dumps(bad, ensure_ascii=False, default=str))
                self.assertNotIn("rows", bad["current"])
                with self.assertRaises(frappe.ValidationError):
                    action("adopt", bad)
                action("cancel", bad)
                packet = begin()
                waiting = read()
                frappe.set_user(gateway)
                ack = send(packet)
                self.assertEqual(ack["status"], "received")
                self.assertTrue(send(packet)["reused"])
                with self.assertRaises(frappe.ValidationError):
                    send(dict(packet, firmware="changed"))
                frappe.set_user(therapist)
                with self.assertRaises(frappe.ValidationError):
                    action("adopt", waiting)
                view = read()
                self.assertEqual(view["current"]["rows"][1]["value"], "0.25")
                self.assertEqual(frappe.db.get_value(task.doctype, name, "status"), "Assigned")
                frappe.db.set_value("Rehab Resource", device.name, "enabled", 0)
                with self.assertRaises(frappe.ValidationError):
                    action("adopt", view)
                frappe.db.set_value("Rehab Resource", device.name, "enabled", 1)
                rid = str(uuid4())
                action("adopt", view, rid)
                action("adopt", view, rid)
                work = rpc("assessment_workbench_api.get_workspace", name=name)
                self.assertEqual(work["task"]["total_score"], 2)
                self.assertEqual(work["task"]["status"], "In Progress")
                self.assertEqual(read()["history"][0]["record"], packet["record_id"])
                self.assertFalse(work["task"]["conclusion"])
                # A second reading never overwrites previously saved scores.
                collision = begin()
                frappe.set_user(gateway)
                self.assertEqual(send(collision)["status"], "isolated")
                frappe.set_user(therapist)
                action("cancel", read())
                config["fields"] = config["fields"][1:]
                reference = begin()
                del reference["measurements"]["item"]
                frappe.set_user(gateway)
                self.assertEqual(send(reference)["status"], "received")
                frappe.set_user(therapist)
                action("adopt", read())
                final = read()
                self.assertEqual(final["modified"], str(work["task"]["modified"]))
                self.assertEqual(final["history"][0]["mode"], "reference")
                post_fields(
                    "assessment_workbench_api.submit",
                    name=name,
                    expected_modified=final["modified"],
                    responses=[dict(idx=1, answered=1, score=2)],
                    assessed_at=str(frappe.utils.now_datetime()),
                    conclusion="隔离确认",
                )
                self.assertEqual(read()["history"][0]["record"], reference["record_id"])
                self.assertEqual(read()["devices"], [])
                with self.assertRaises(frappe.PermissionError):
                    action("open", final)
        finally:
            frappe.conf.rehab_assessment_devices = settings
            frappe.set_user(therapist)

    def _self_portal(self, issue, assessment, patient, doctor, therapist, company):
        from rehab.patient_portal_rules import ROLE

        self.account(ADMIN)
        reviewer = frappe.session.user
        frappe.set_user("Administrator")

        def website():
            user = (
                frappe.get_doc(
                    dict(
                        doctype="User",
                        email=uuid4().hex + "@example.invalid",
                        first_name="自评验收",
                        user_type="Website User",
                        send_welcome_email=0,
                    )
                )
                .insert()
                .name
            )
            frappe.get_doc(
                dict(
                    doctype="Rehab Individual Authorization",
                    account=user,
                    function_key=ROLE,
                    enabled=1,
                    reason="隔离门户验收",
                )
            ).insert()
            return user

        user = website()
        other = website()
        frappe.db.set_value("Patient", patient, "user_id", user, update_modified=False)
        access = post_fields(
            "patient_portal_api.create_access",
            patient=patient,
            company=company,
            portal_user=user,
            care_contact="Administrator",
            expires_on=frappe.utils.today(),
            identity_reference="隔离用户",
            request_id=str(uuid4()),
            identity_confirmed=True,
        )["access"]
        frappe.set_user(user)
        post_fields(
            "patient_portal_api.accept_consent",
            name=access["name"],
            consent_digest=access["consent_digest"],
            confirmed=True,
        )
        frappe.set_user("Administrator")
        template = assessment["template"]
        editor = rpc("scale_bank.get_editor", template=template)
        values = editor["values"]
        values.update(self_report=True, reviewer=reviewer, source_reference="仅用于隔离验收")
        values["items"][0].update(
            kind="Choices",
            minimum=None,
            maximum=None,
            options=[dict(score=0, label="合成甲"), dict(score=2, label="合成乙")],
        )
        draft = post(
            "scale_bank.save_draft",
            template=template,
            stamp=editor["stamp"],
            values=values,
            request_id=str(uuid4()),
        )["profile"]
        check = post(
            "scale_bank.submit_revision", name=draft["name"], modified=str(draft["modified"])
        )["profile"]

        def pending_scales():
            return {r["name"] for r in rpc("scale_bank.get_my_pending_reviews")["items"]}

        self.assertNotIn(check["name"], pending_scales())
        if doctor.user_id != reviewer:
            frappe.set_user(doctor.user_id)
            self.assertNotIn(check["name"], pending_scales())
        frappe.set_user(reviewer)
        self.assertIn(check["name"], pending_scales())
        post(
            "scale_bank.review_revision",
            name=check["name"],
            modified=str(check["modified"]),
            decision="approve",
            reason="核对隔离版本",
            clinical_confirmed=True,
            rights_confirmed=True,
        )
        self.assertNotIn(check["name"], pending_scales())
        frappe.set_user(doctor.user_id)
        order = issue(assessment)
        name = rpc("doctor_workstation.get_order", name=order["name"], doctype=order["doctype"])[
            "tasks"
        ][0]["name"]

        def work():
            return rpc("assessment_workbench_api.get_workspace", name=name)

        def act(action, version):
            return post(
                "assessment_self.handle",
                name=name,
                action=action,
                version=version,
                confirmed=True,
                request_id=str(uuid4()),
                reason="请复核第一项",
            )

        frappe.set_user(therapist)
        opened = work()
        frappe.db.savepoint("device_probe")
        try:
            self._device_capture(name, therapist)
        finally:
            frappe.db.rollback(save_point="device_probe")
            frappe.set_user(therapist)
        act("invite", opened["self_report"]["version"])
        with self.assertRaisesRegex(frappe.ValidationError, "自评"):
            post_fields(
                "assessment_workbench_api.save_draft",
                name=name,
                expected_modified=str(opened["task"]["modified"]),
                responses=[dict(idx=1, answered=1, score=2)],
            )
        with self.assertRaises(frappe.PermissionError):
            rpc("assessment_self.patient_home")

        def home():
            frappe.local.session.data.csrf_token = "isolated"
            result = rpc("assessment_self.patient_home")
            self.assertEqual(result["csrf_token"], "isolated")
            return result["rows"]

        frappe.set_user(user)
        invitation = home()[0]["invitation"]

        def read():
            return rpc("assessment_self.patient_form", invitation=invitation)

        def save(form, v, submit=True, request=None):
            return post(
                "assessment_self.patient_save",
                invitation=invitation,
                version=form["version"],
                choices=[v],
                submit=submit,
                confirmed=True,
                notice=form["notice"],
                request_id=request or str(uuid4()),
            )

        form = read()
        self.assertNotIn("score", json.dumps(form))
        self.assertEqual(form["items"][0]["labels"], ["合成甲", "合成乙"])
        frappe.set_user(other)
        self.assertEqual(home(), [])
        with self.assertRaises(frappe.PermissionError):
            read()
        with self.assertRaises(frappe.PermissionError):
            save(form, 0)
        frappe.set_user(user)
        with self.assertRaises(frappe.ValidationError):
            save(form, 2)
        with self.assertRaises(frappe.ValidationError):
            save(form, None)
        with self.assertRaises(frappe.ValidationError):
            post(
                "assessment_self.patient_save",
                invitation=invitation,
                version=form["version"],
                choices=[0],
                submit=False,
                confirmed=False,
                notice=form["notice"],
                request_id=str(uuid4()),
            )
        draft = save(form, 0, False)
        self.assertEqual(read()["choices"], [0])
        with self.assertRaises(frappe.ValidationError):
            save(form, 1)
        rid = str(uuid4())
        result = save(draft, 0, request=rid)
        self.assertEqual(result, save(draft, 0, request=rid))
        self.assertNotIn("choices", result)
        frappe.set_user(therapist)
        status = work()["self_report"]
        self.assertEqual(status["answers"][0]["label"], "合成甲")
        for layout in ("patient", "task"):
            queue = rpc(
                "assessment_workbench_api.get_tasks", patient=patient, scope="mine", layout=layout
            )
            waiting = next(r for r in queue["tasks"] if r["name"] == name)
            self.assertEqual(waiting["self_status"], "submitted")
            self.assertNotIn("answers", waiting)
        act("return", status["version"])
        frappe.set_user(user)
        returned = read()
        self.assertEqual(returned["reason"], "请复核第一项")
        save(returned, 1)
        frappe.set_user(therapist)
        status = work()["self_report"]
        frappe.db.savepoint("revoked_self")
        try:
            frappe.set_user(user)
            post_fields("patient_portal_api.revoke_access", name=access["name"], reason="隔离撤回")
            with self.assertRaises(frappe.PermissionError):
                read()
            frappe.set_user(therapist)
            denied = work()["self_report"]
            self.assertTrue(denied["unavailable"])
            self.assertNotIn("answers", denied)
            with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
                act("adopt", status["version"])
            act("cancel", status["version"])
        finally:
            frappe.db.rollback(save_point="revoked_self")
        frappe.set_user(therapist)
        act("adopt", status["version"])
        adopted = work()
        self.assertEqual(adopted["task"]["status"], "In Progress")
        self.assertEqual(adopted["task"]["total_score"], 2)
        frappe.set_user(user)
        self.assertEqual(home(), [])
        with self.assertRaises(frappe.PermissionError):
            read()
        frappe.set_user(therapist)
        submitted = post_fields(
            "assessment_workbench_api.submit",
            name=name,
            expected_modified=str(adopted["task"]["modified"]),
            responses=[dict(idx=1, answered=1, score=2)],
            assessed_at=str(frappe.utils.now_datetime()),
            conclusion="医护核对",
        )
        self.assertEqual(submitted["task"]["status"], "Completed")

    def _initial_routes(self,assessment,key,patient,context,doctor,therapist,leads):
        frappe.db.savepoint("initial_routes")
        company=doctor.rehab_staff_company
        try:
            def issue(item):
                draft=post("doctor_workstation.save_draft",key=key,source_modified=context["modified"],
                           items=[item],request_id=str(uuid4()))
                preview=post("doctor_workstation.preview_submit",name=draft["name"],modified=draft["modified"])
                return post("doctor_workstation.confirm",token=preview["token"],request_id=str(uuid4()))["results"][0]
            with self.assertRaises(frappe.ValidationError):
                issue(dict(assessment,due_date="2099-12-31"))
            with self.assertRaises(frappe.PermissionError):
                rpc("assessment_packages.options")
            self.account(ADMIN)
            options=rpc("assessment_packages.options")
            self.assertIn(company,options["companies"])
            values=dict(company=company,department=doctor.department,title="隔离套餐",stages=["Initial"],
                        enabled=True,items=[dict(template=assessment["template"],role=THERAPIST,required=True)])
            package=post("assessment_packages.save",**values,request_id=str(uuid4()))
            self.assertEqual(package["version"],1)
            revision=dict(values,id=package["id"],version=1)
            version2=post("assessment_packages.save",**revision,request_id=str(uuid4()))
            self.assertEqual(version2["version"],2)
            with self.assertRaises(frappe.ValidationError):
                post("assessment_packages.save",**revision,request_id=str(uuid4()))
            listed=rpc("assessment_packages.listing",company=company)
            self.assertEqual(sorted(r["version"] for r in listed if r["id"]==package["id"]),[1,2])
            frappe.set_user(doctor.user_id)
            catalog=rpc("initial_assessment.picker",key=key)
            self.assertIn(doctor.department,catalog["departments"])
            self.assertIn(package["id"],[r["id"] for r in catalog["packages"]])
            routed={k:v for k,v in assessment.items() if k not in ("role","assignee")}
            with self.assertRaises(frappe.ValidationError):
                issue(dict(routed,route_department=doctor.department,package_id=package["id"],package_version=1))
            order=issue(dict(routed,route_department=doctor.department,package_id=package["id"],package_version=2))
            self.assertEqual(order["status"],"Effective")
            preview=post("doctor_workstation.preview_action",name=order["name"],doctype=order["doctype"],
                         modified=str(frappe.db.get_value(order["doctype"],order["name"],"modified")),
                         action="stop",reason="隔离撤回")
            self.assertTrue(preview["summary"]["plan"]["awaiting_department"])
            with self.assertRaises(frappe.ValidationError):
                issue(assessment)
            frappe.set_user(leads[1])
            with self.assertRaises(frappe.PermissionError):
                rpc("assessment_routing.candidates",name=order["name"])
            frappe.set_user(leads[0])
            inbox=rpc("assessment_routing.inbox")
            row=next(r for r in inbox["rows"] if r["name"]==order["name"])
            options=rpc("assessment_routing.candidates",name=row["name"])
            self.assertIn(therapist,[r["value"] for r in options])
            command=dict(name=row["name"],modified=row["modified"],assignee=therapist,request_id=str(uuid4()))
            with self.assertRaises(frappe.PermissionError):
                post("assessment_routing.assign",**dict(command,assignee=doctor.user_id))
            assigned=post("assessment_routing.assign",**command)
            self.assertEqual(assigned,post("assessment_routing.assign",**command))
            with self.assertRaises(frappe.ValidationError):
                post("assessment_routing.assign",**dict(command,request_id=str(uuid4())))
            frappe.set_user(therapist)
            opened=rpc("assessment_workbench_api.get_workspace",name=assigned["task"])
            self.assertTrue(opened["capabilities"]["can_edit"])
            frappe.set_user(doctor.user_id)
            detail=rpc("doctor_workstation.get_order",name=row["name"],doctype=order["doctype"])
            self.assertEqual(detail["tasks"][0]["name"],assigned["task"])
            stop=post("doctor_workstation.preview_action",name=row["name"],doctype=order["doctype"],
                      modified=row["modified"],action="stop",reason="隔离停止")
            post("doctor_workstation.confirm",token=stop["token"],request_id=str(uuid4()))
            self.assertEqual(frappe.db.get_value("Rehab Assessment Task",assigned["task"],"status"),"Cancelled")
        finally:
            frappe.db.rollback(save_point="initial_routes")
            frappe.set_user(doctor.user_id)
        frappe.db.savepoint("initial_team")
        try:
            order = issue(assessment)
            name = rpc(
                "doctor_workstation.get_order", name=order["name"], doctype=order["doctype"]
            )["tasks"][0]["name"]
            report = rpc("initial_assessment.report", key=key, patient=patient)

            def event(action, version, **kwargs):
                return post(
                    "assessment_coordination.record",
                    name=name,
                    action=action,
                    version=version,
                    request_id=str(uuid4()),
                    **kwargs,
                )

            def transfer(action, version, target=name, **kwargs):
                return post(
                    "assessment_coordination.transfer",
                    name=target,
                    action=action,
                    version=version,
                    request_id=str(uuid4()),
                    **kwargs,
                )

            team = event(
                "invite",
                report["rows"][0]["team"]["version"],
                key=key,
                patient=patient,
                discipline="作业治疗",
                note="请反馈",
            )
            frappe.set_user(therapist)
            self.assertIn(
                name, [r["name"] for r in rpc("assessment_coordination.inbox")["pending"]]
            )
            stale = team["version"]
            team = event("reply", stale, note="反馈意见")
            with self.assertRaises(frappe.ValidationError):
                event("reply", stale, note="重复反馈")
            opened = rpc("assessment_workbench_api.get_workspace", name=name)
            values = dict(
                name=name,
                assessed_at=str(frappe.utils.now_datetime()),
                conclusion="隔离评估",
                responses=[dict(idx=1, answered=1, score=2)],
            )
            draft = post_fields(
                "assessment_workbench_api.save_draft",
                expected_modified=str(opened["task"]["modified"]),
                **values,
            )
            team = rpc("assessment_coordination.task_state", name=name)
            team = event(
                "issue",
                team["version"],
                note="设备故障",
                reason="人员或设备不可用",
                plan="等待处理",
            )
            self.assertEqual(
                rpc("assessment_workbench_api.get_workspace", name=name)["coordination"]["issue"],
                "人员或设备不可用",
            )
            frappe.set_user(doctor.user_id)
            report = rpc("initial_assessment.report", key=key, patient=patient)
            self.assertIn("异常待处理", report["checks"][0])
            self.assertEqual(report["rows"][0]["team"]["events"][1]["note"], "反馈意见")
            frappe.set_user(therapist)
            values["expected_modified"] = str(draft["task"]["modified"])
            with self.assertRaisesRegex(frappe.ValidationError, "异常"):
                post_fields("assessment_workbench_api.submit", **values)
            team = event("resolve", team["version"], note="已恢复")
            frappe.set_user(leads[1])
            with self.assertRaises(frappe.PermissionError):
                rpc("assessment_coordination.candidates", name=name)
            frappe.set_user(leads[0])
            queue = rpc("assessment_coordination.department")
            row = next(r for r in queue["rows"] if r["name"] == name)
            self.assertIn(
                leads[2], [r["value"] for r in rpc("assessment_coordination.candidates", name=name)]
            )

            def current():
                return next(
                    r
                    for r in rpc("assessment_coordination.department")["rows"]
                    if r["name"] == name
                )

            transfer("offer", row["version"], receiver=leads[2], note="调整排班")
            transfer("cancel", current()["version"], note="撤回重排")
            self.assertFalse(current()["transfer"])
            transfer("offer", current()["version"], receiver=leads[2], note="调整排班")
            frappe.set_user(leads[2])
            hand = next(
                r for r in rpc("assessment_coordination.inbox")["transfers"] if r["task"] == name
            )
            transfer("decline", hand["version"], hand["name"], note="当日请假")
            frappe.set_user(leads[0])
            transfer("offer", current()["version"], receiver=leads[2], note="调整排班")
            frappe.set_user(therapist)
            self.assertTrue(
                rpc("assessment_workbench_api.get_workspace", name=name)["coordination"]["transfer"]
            )
            with self.assertRaisesRegex(frappe.ValidationError, "交接"):
                post_fields("assessment_workbench_api.save_draft", **values)
            frappe.set_user(leads[2])
            hand = next(
                r for r in rpc("assessment_coordination.inbox")["transfers"] if r["task"] == name
            )
            transfer("accept", hand["version"], hand["name"])
            opened = rpc("assessment_workbench_api.get_workspace", name=name)
            self.assertTrue(opened["capabilities"]["can_edit"])
            self.assertEqual(opened["task"]["total_score"], 2)
            frappe.set_user(therapist)
            with self.assertRaises(frappe.PermissionError):
                rpc("assessment_coordination.task_state", name=name)
        finally:
            frappe.db.rollback(save_point="initial_team")
            frappe.set_user(doctor.user_id)
        frappe.db.savepoint("self_portal")
        try:
            self._self_portal(issue,assessment,patient,doctor,therapist,company)
        finally:
            frappe.db.rollback(save_point="self_portal")
            frappe.set_user(doctor.user_id)
        frappe.db.savepoint("initial_self")
        try:
            order=issue(dict(assessment,assignee=doctor.user_id,role=PHYSICIAN))
            target,=rpc("initial_assessment.mine",key=key)
            opened=rpc("assessment_workbench_api.get_workspace",name=target["name"])
            self.assertTrue(opened["capabilities"]["can_submit"])
            values=dict(name=target["name"],assessed_at=str(frappe.utils.now_datetime()),conclusion="本人评估",
                        responses=[dict(idx=1,answered=1,score=2)])
            draft=post_fields("assessment_workbench_api.save_draft",expected_modified=str(opened["task"]["modified"]),**values)
            final=post_fields("assessment_workbench_api.submit",expected_modified=str(draft["task"]["modified"]),**values)
            self.assertEqual(final["task"]["status"],"Completed")
            self.assertEqual(rpc("initial_assessment.mine",key=key),[])
        finally:
            frappe.db.rollback(save_point="initial_self")
            frappe.set_user(doctor.user_id)

    def _assess(self, create, label, key, patient, doctor, therapist, day, now, stage="Initial", episode=None, leads=None, reuse=None):
        # Only the isolated fixture uses Administrator. Exercise the two standalone jobs via RPC.
        frappe.set_user("Administrator")
        if reuse:
            template, parameter = reuse
        else:
            parameter = create("Patient Assessment Parameter", assessment_parameter=label + "Question")
            template = create(
                "Patient Assessment Template",
                assessment_name=label + "Scale",
                assessment_description="隔离验收单项量表",
                scale_min=1,
                scale_max=5,
                parameters=[dict(assessment_parameter=parameter.name)],
            )


        frappe.set_user(doctor.user_id)
        templates = rpc("doctor_workstation.references", key=key, kind="template", keyword=label)
        self.assertIn(template.name, {row["value"] for row in templates})
        candidates = rpc("doctor_workstation.references", key=key, kind="assessor", keyword=therapist)
        self.assertEqual([row["roles"] for row in candidates if row["value"] == therapist], [[THERAPIST]])
        reviewers = rpc("doctor_workstation.references", key=key, kind="assessment_reviewer", keyword=therapist)
        self.assertNotIn(therapist, {row["value"] for row in reviewers})
        rule = rpc("doctor_workstation.get_review_requirement", key=key, kind="Assessment", template=template.name)
        self.assertFalse(rule["required"], rule["reason"])
        assessment = dict(
            kind="Assessment", template=template.name, stage=stage,
            due_date=str(now.date() if stage=="Initial" and key.startswith("pe:") else day),
            assignee=therapist, role=THERAPIST, notes="隔离验收初评",
        )
        context = rpc("doctor_workstation.get_context", key=key)["context"]
        if stage == "Initial" and key.startswith("pe:"):
            # Run a separate multi-scale order, then restore the single-scale fixture.
            if leads:
                self._initial_routes(assessment,key,patient,context,doctor,therapist,leads)
            frappe.db.savepoint("initial_pair")
            try:
                frappe.set_user("Administrator")
                second = create("Patient Assessment Template", assessment_name=label + "ScaleTwo",
                                assessment_description="隔离组合", scale_min=0, scale_max=4,
                                parameters=[dict(assessment_parameter=parameter.name)])
                frappe.set_user(doctor.user_id)
                self.assertFalse(rpc("initial_assessment.check_scale",key=key,template=second.name)["required"])
                pair = post("doctor_workstation.save_draft", key=key, source_modified=context["modified"],
                            items=[assessment, dict(assessment,template=second.name)], request_id=str(uuid4()))
                checked = post("doctor_workstation.preview_submit", name=pair["name"], modified=pair["modified"])
                self.assertEqual(checked["summary"]["new_count"], 2)
                sent = post("doctor_workstation.confirm", token=checked["token"], request_id=str(uuid4()))
                self.assertEqual(len(sent["results"]), 2)
                frappe.set_user(therapist)
                jobs = rpc("assessment_workbench_api.get_tasks",patient=patient,scope="mine")["tasks"]
                self.assertEqual(len(jobs), 2)
                grouped=rpc("assessment_workbench_api.get_tasks",patient=patient,scope="mine",layout="patient")
                self.assertEqual(len(grouped["tasks"]),1)
                self.assertEqual(grouped["tasks"][0]["group_total"],2)
                self.assertEqual(grouped["counts"]["pending"],2)
                scope = rpc("assessment_workbench_api.get_workspace",name=jobs[0]["name"])["related_tasks"]
                self.assertEqual({r["name"] for r in scope},{r["name"] for r in jobs})
            finally:
                frappe.db.rollback(save_point="initial_pair")
                frappe.set_user(doctor.user_id)
        assessment_draft = post(
            "doctor_workstation.save_draft", key=key, source_modified=context["modified"],
            items=[assessment], request_id=str(uuid4()),
        )
        assessed_preview = post(
            "doctor_workstation.preview_submit",
            name=assessment_draft["name"], modified=assessment_draft["modified"],
        )
        self.assertEqual(assessed_preview["summary"]["new_count"], 1)
        issue = dict(token=assessed_preview["token"], request_id=str(uuid4()))
        issued = post("doctor_workstation.confirm", **issue)
        self.assertEqual(post("doctor_workstation.confirm", **issue)["results"], issued["results"])
        assessment_order, = issued["results"]
        self.assertEqual(assessment_order["status"], "Effective")
        visible = rpc("doctor_workstation.get_context", key=key)["records"]
        expected_count = {"Initial": 1, "Interim": 2, "Final": 3}[stage]
        self.assertIn(assessment_order["name"],
            [row["name"] for row in visible if any(item["kind"] == "Assessment"
                                                   for item in row.get("order_items", []))],
        )
        task, = rpc(
            "doctor_workstation.get_order", name=assessment_order["name"], doctype=assessment_order["doctype"]
        )["tasks"]
        task_id = task["name"]
        if episode:
            params = dict(patient=patient,key=key,episode=episode)
            current = rpc("doctor_pathway.workspace", **params)
            self.assertIn(task_id, [r["name"] for r in current["reports"] if r["status"]=="Assigned"])
            if stage=="Final":
                from rehab.assessment_context import validate_time
                pending = frappe.get_doc("Rehab Assessment Task",task_id)
                pending.assessed_at = now
                with self.assertRaises(frappe.ValidationError):
                    validate_time(pending, require=True, writing=True)
            request = dict(**params, name=task_id,request=str(uuid4()),confirmed=True)
            link = post("doctor_pathway.link_reassessment", **request)
            self.assertEqual(link,post("doctor_pathway.link_reassessment", **request))
            if stage == "Interim":
                agenda = rpc("doctor_pathway.workspace", **params)["interim"]
                self.assertEqual(agenda["pending"], [task_id])
                self.assertEqual(agenda["reports"], [])
                with self.assertRaises(frappe.ValidationError):
                    rpc("interim_review.view", **params, assessment=task_id)
        self.assertEqual((task["assigned_by"], task["assigned_to"]), (doctor.user_id, therapist))
        source = "inpatient_record" if key.startswith("ip:") else "patient_encounter"
        self.assertEqual((task["patient"], task[source]), (patient, key[3:]))

        workbench = "assessment_workbench_api."
        self.account(THERAPIST)
        with self.assertRaises(frappe.PermissionError):
            rpc(workbench + "get_workspace", name=task_id)
        frappe.set_user(therapist)
        mine = dict(patient="", scope="mine")
        self.assertEqual(self._counts()["assess"], 1)
        pending = rpc(workbench + "get_tasks", **mine)["tasks"]
        self.assertEqual([(row["name"], row["status"]) for row in pending], [(task_id, "Assigned")])
        opened = rpc(workbench + "get_workspace", name=task_id)
        self.assertTrue(opened["capabilities"]["can_submit"])
        self.assertEqual([r["name"] for r in opened["related_tasks"]], [task_id])
        with self.assertRaises(frappe.PermissionError):
            rpc("initial_assessment.report", patient=patient, key=key)
        if stage == "Initial":
            frappe.set_user(doctor.user_id)
            catalog = rpc("initial_assessment.picker", key=key)
            self.assertIn((template.name, 1), [(r["value"], r["count"]) for r in catalog["scales"]])
            saved = post("initial_assessment.preference", key=key, version=catalog["version"],
                         action="save", projects=[template.name], title="隔离套餐")
            self.assertEqual(saved["bundles"][0]["projects"], [template.name])
            state = rpc("initial_assessment.report", patient=patient, key=key)
            self.assertEqual(state["rows"][0]["status"], "Assigned")
            with self.assertRaises(frappe.ValidationError):
                post("initial_assessment.save_report", patient=patient, key=key, version=state["version"],
                     confirm=True, request_id=str(uuid4()), report=dict(conclusion="待完成", problems=[]))
            frappe.set_user(therapist)
        question, = opened["task"]["responses"]
        self.assertEqual(question["parameter"], parameter.name)
        self.assertIsNone(question["score"])
        answers = dict(
            name=task_id, assessed_at=str(now), conclusion="隔离验收结论", recommendations="隔离验收建议",
            responses=[dict(idx=question["idx"], answered=1, score=2)],
        )
        progress = post_fields(
            workbench + "save_draft", **answers, expected_modified=str(opened["task"]["modified"])
        )["task"]
        self.assertEqual(progress["status"], "In Progress")
        submitted = post_fields(workbench + "submit", **answers, expected_modified=str(progress["modified"]))
        self.assertFalse(submitted["capabilities"]["can_edit"])
        self.assertEqual(self._counts()["assess"], 0)
        self.assertEqual(rpc(workbench + "get_tasks", **mine)["tasks"], [])
        results = rpc(workbench + "get_tasks", **mine, view="results")["tasks"]
        self.assertEqual(len(results), expected_count)
        self.assertIn((task_id, "Completed"), [(row["name"], row["status"]) for row in results])
        analysis = rpc("assessment_progress.view", patient=patient, anchor=task_id)
        self.assertIn(task_id, [p["name"] for g in analysis["groups"] for p in g["points"]])
        self.assertFalse(any(g["goals"] for g in analysis["groups"]))
        with self.assertRaises(frappe.PermissionError):
            rpc("assessment_progress.view", patient=patient + "wrong", anchor=task_id)

        frappe.set_user(doctor.user_id)
        history = rpc("doctor_workstation.get_context", key=key)["assessment_history"]
        self.assertEqual(len(history), expected_count)
        self.assertIn((task_id, key[3:]), [(row["name"], row[source]) for row in history])
        self.assertEqual(history[0]["total_score"], 2)
        self.assertTrue(history[0]["series_key"])
        self.assertNotIn("responses", history[0])
        reviewed = rpc("doctor_workstation.get_assessment", name=task_id)["task"]
        self.assertEqual((reviewed["status"], reviewed["docstatus"], reviewed["total_score"]), ("Completed", 1, 2))
        self.assertEqual((reviewed["submitted_by"], reviewed["assessment_template"]), (therapist, template.name))
        self.assertEqual(reviewed["conclusion"], answers["conclusion"])
        cited = rpc("physician_chart.references", patient=reviewed["patient"],key=key,kind="assessment")["rows"]
        self.assertIn(task_id,[r["name"] for r in cited])
        self.assertIn(answers["conclusion"],cited[0]["body"])
        self.assertEqual(reviewed["recommendations"], answers["recommendations"])
        if stage == "Initial":
            with self.assertRaises(frappe.PermissionError):
                rpc("initial_assessment.report", patient=patient + "wrong", key=key)
            state = rpc("initial_assessment.report", patient=patient, key=key)
            self.assertEqual(state["rows"][0]["total_score"], 2)
            problem = dict(title="功能问题", selected=True, observation="隔离基线", source=task_id,
                           rehab_diagnosis="隔离诊断甲", diagnosis_code="QA-01", severity="轻度", domain="运动功能")
            request = dict(patient=patient, key=key, version=state["version"], request_id=str(uuid4()),
                           confirm=False, report=dict(conclusion="综合评定", problems=[problem]))
            endpoint = "initial_assessment.save_report"
            with self.assertRaises(frappe.ValidationError):
                post(endpoint, **{**request, "report":dict(problems=[dict(problem, source="wrong")])})
            with self.assertRaises(frappe.ValidationError):
                post(endpoint, **{**request, "confirm":True, "report":dict(
                    conclusion="核对", problems=[dict(problem, rehab_diagnosis="")])})
            draft = post(endpoint, **request)
            self.assertEqual(post(endpoint, **request)["number"], draft["number"])
            with self.assertRaises(frappe.ValidationError):
                post(endpoint, **{**request, "request_id":str(uuid4())})
            signed = post(endpoint, **{**request, "version":draft["version"], "confirm":True, "request_id":str(uuid4())})
            current = rpc("initial_assessment.report", patient=patient, key=key)
            self.assertTrue(current["confirmed"])
            self.assertEqual(current["version"], signed["version"])
            self.assertEqual(current["report"]["problems"], [problem])
            with patch("rehab.assessment_report_api.options", return_value={"can_print":False}):
                with self.assertRaises(frappe.PermissionError):
                    post("initial_assessment.prepare_print", key=key, patient=patient,
                         version=current["version"], request_id=str(uuid4()))
            with self.assertRaises(frappe.ValidationError):
                post(endpoint, **{**request, "version":signed["version"], "request_id":str(uuid4())})

        return template, parameter

    def _interruption(self, task, key, doctor, detail, perform, clock):
        """Exercise an alternative outcome, then restore the running synthetic task."""
        therapist = frappe.session.user
        frappe.db.savepoint("handoff_branch")
        try:
            frappe.set_user("Administrator")
            frappe.get_doc("User", doctor).remove_roles("Physician", "Healthcare Administrator")
            frappe.set_user(therapist)
            state = post_fields("interruption_api.get_state", name=task)
            self.assertTrue(state["can_register"])
            self.assertEqual([row["value"] for row in state["receivers"]], [doctor])
            interruption = dict(
                expected_modified=detail["run"]["execution"]["modified"], amount="0",
                unit=detail["run"]["units"][0], reason="隔离验收中断", handling="隔离验收交接",
                end_draft_revision=detail["run"]["draft"]["name"],
                result="未完成", reaction="无", time_mode="Now",
            )
            with self.assertRaises(frappe.ValidationError):
                perform("interrupt_submit", detail, receiver=therapist, **interruption)
            stopped = perform("interrupt_submit", detail, receiver=doctor, **interruption)
            self.assertFalse(stopped["can_finalize"])
            self.assertEqual(stopped["handoff"]["status"], "PendingReview")
            self.assertFalse(stopped["handoff"]["received"])
            self.assertEqual(stopped["run"]["draft"]["form_kind"], "Interrupt")
            self.assertFalse(stopped["billing"])
            self.assertEqual(stopped["run"]["execution"]["status"], "Interrupted")
            workstation = "doctor_workstation."
            target = dict(key=key, name=task)
            with self.assertRaises(frappe.PermissionError):
                rpc(workstation + "get_interruption", **target)
            frappe.set_user(doctor)
            self.assertNotIn("Healthcare Administrator", frappe.get_roles())
            self.assertNotIn("Physician", frappe.get_roles())
            self.assertEqual(set(frappe.get_roles()).intersection(JOBS), {PHYSICIAN})
            if key.startswith("ip:") and not done(MARKER):
                with self.assertRaises(frappe.PermissionError):
                    rpc("doctor_workstation.get_context", key=key)
                frappe.set_user("Administrator")
                frappe.get_doc("User", doctor).add_roles("Physician")
                frappe.set_user(doctor)
            rows = rpc("doctor_workstation.get_context", key=key)["records"]
            only_order, = [r for r in rows if r["kind"] == "Treatment" and r["status"] == "Authorized"]
            if key.startswith("pe:"):
                self.assertEqual(only_order["progress"]["reserved"], 1)
                self.assertEqual(only_order["progress"]["completed"], 0)
            queue = rpc(workstation + "get_interruptions", key=key)
            self.assertEqual(queue["total"], 1)
            self.assertEqual([(r["name"], r["status"]) for r in queue["rows"]], [(task, "PendingReview")])
            with self.assertRaises(frappe.PermissionError):
                rpc(workstation + "get_interruption", key=key, name="missing-" + uuid4().hex)
            current = rpc(workstation + "get_interruption", **target)
            self.assertTrue(current["can_receive"] and current["can_review"])
            receipt = dict(**target, acknowledged=1, request_id=str(uuid4()))
            received = post_fields(workstation + "receive_interruption", **receipt)
            self.assertTrue(post_fields(workstation + "receive_interruption", **receipt)["recovered"])
            self.assertEqual(received["event"]["action"], "Received")
            from datetime import timedelta
            clock.instant += timedelta(seconds=1)
            review = dict(**target, acknowledged=1, request_id=str(uuid4()), decision="Hold",
                          content="隔离站复核意见", expected_review="")
            reviewed = post_fields(workstation + "review_interruption", **review)
            self.assertFalse(reviewed["billing_created"])
            self.assertTrue(post_fields(workstation + "review_interruption", **review)["recovered"])
            with self.assertRaises(frappe.TimestampMismatchError):
                post_fields(workstation + "review_interruption", **dict(review, request_id=str(uuid4())))
            closed = rpc(workstation + "get_interruption", **target)
            self.assertEqual(closed["status"], "Reviewed")
            self.assertEqual([row["action"] for row in closed["events"]], ["Received", "Review"])
            self.assertFalse(closed["can_receive"])
            self.assertFalse(closed["can_makeup"])
        finally:
            frappe.db.rollback(save_point="handoff_branch")
            frappe.set_user(therapist)

    def _execute_appointment(self, task, patient, episode, key, label, selected, doctor):
        """Simulate the hospital clock without changing host time or persisting backdated records."""
        import datetime as dt
        from datetime import timedelta
        from types import SimpleNamespace
        from frappe.utils import data as clock

        original = dt.datetime
        start = original.fromisoformat(str(selected["starts_at"]))
        end = original.fromisoformat(str(selected["ends_at"]))

        # Preserve isinstance checks and native values for Frappe serialization.
        class ClockType(type):
            def __instancecheck__(cls, value):
                return isinstance(value, original)

        class Clock(original, metaclass=ClockType):
            def __new__(cls, *args, **kwargs):
                return original(*args, **kwargs)

            instant = start - timedelta(minutes=5)

            @classmethod
            def now(cls, tz=None):
                return cls.instant.replace(tzinfo=tz)

        virtual = SimpleNamespace(**{**vars(dt), "datetime": Clock})
        timer = patch.object(clock, "datetime", virtual)
        timer.start()
        self.addCleanup(timer.stop)

        def refresh():
            return rpc("therapist_console.detail", name=task)

        def perform(action, state, **extra):
            target = "rehab.therapist_console.command"
            body = dict(name=task, expected_modified=state["task"]["modified"])
            if action in ("execution_identity", "execution_claim", "execution_risk", "execution_start"):
                body.update(patient=patient, episode=episode["name"], encounter_key=key)
            args = frappe._dict(
                action=action,
                request=str(uuid4()),
                data=json.loads(json.dumps({**body, **extra}, default=str)),
            )
            req = Request(EnvironBuilder(path="/api/method/" + target, method="POST").get_environ())
            with (
                patch.object(frappe.local, "request", req, create=True),
                patch.object(frappe.local, "form_dict", args, create=True),
            ):
                execute_cmd(target)

            Clock.instant += timedelta(seconds=1)
            return refresh()

        detail = refresh()

        self.assertTrue(detail["can_arrive"], detail.get("arrival_blocker") or detail.get("arrival"))
        detail = perform(
            "checkin_arrive",
            detail,
            patient_id=patient,
            patient_name=detail["identity"]["patient_name"],
            actual_at=str(Clock.instant),
            method="证件与本人核对",
            reason="隔离站验收",
            identity_confirmed=True,
        )
        self.assertIn(detail["arrival"]["status"], ["Arrived", "Waiting"])
        self.assertEqual(detail["episode"], episode["name"])

        def handle(action, state, reason=""):
            return perform(action, state, expected_modified=state["arrival"]["modified"],
                           task_version=state["task"]["modified"], reason=reason)

        self.assertIn("checkin_call", detail["checkin_actions"])
        called = handle("checkin_call", detail)
        self.assertEqual(called["arrival"]["calls"], 1)
        with self.assertRaises(frappe.TimestampMismatchError):
            handle("checkin_call", detail)
        missed = handle("checkin_miss", called, "隔离核验未应答")
        self.assertEqual(missed["checkin_actions"], ["checkin_requeue"])
        with self.assertRaises(frappe.ValidationError):
            perform("execution_claim", missed, note="过号不能接单")
        queue = rpc("therapist_console.queue", date=str(start.date()), scope="mine", tab="Attention")
        self.assertEqual(queue["counts"]["Arrival"], 1)
        self.assertEqual(queue["counts"]["Attention"], 1)
        self.assertEqual(queue["data"][0]["flag"], "已过号")
        self.assertNotIn("record", queue["data"][0]["arrival"])
        returned = handle("checkin_requeue", missed, "已返回")
        detail = handle("checkin_present", returned)
        self.assertEqual(detail["arrival"]["status"], "Present")
        self.assertEqual(detail["arrival"]["queue_number"], called["arrival"]["queue_number"])
        self.assertFalse(detail["checkin_actions"])
        detail = perform("execution_claim", detail, note="隔离站验收")

        detail = perform(
            "execution_identity",
            detail,
            method="Manual",
            face_confirmed=1,
            encounter=key,
            episode_id=episode["name"],
            task_id=task,
            patient_id=patient,
            patient_name=detail["identity"]["patient_name"],
            note="隔离站验收",
        )
        detail = perform(
            "execution_risk",
            detail,
            identity_check=detail["onsite"]["identity"]["name"],
            keys=[r["key"] for r in detail["onsite"]["risk"]["checks"]],
            onsite_clear=1,
        )
        Clock.instant = start
        detail = perform(
            "execution_start",
            detail,
            actual_location=label,
            location_confirmed=1,
            identity_check=detail["onsite"]["identity"]["name"],
            risk_check=detail["onsite"]["risk_check"]["name"],
        )

        Clock.instant = start + (end - start) / 2
        detail = perform(
            "execution_observe",
            detail,
            expected_modified=detail["run"]["execution"]["modified"],
            content="隔离验收",
        )
        draft_args = dict(name=task, expected_modified=str(detail["run"]["execution"]["modified"]),
                          form_kind="End", content_json=json.dumps(dict(result="隔离暂存", time_mode="Now")),
                          draft_revision="", request_id=str(uuid4()))
        saved = post_fields("execution_draft_api.save_draft", **draft_args)
        self.assertFalse(saved["billing_created"] or saved["treatment_completed"])
        self.assertTrue(post_fields("execution_draft_api.save_draft", **draft_args)["recovered"])
        with self.assertRaises(frappe.TimestampMismatchError):
            post_fields("execution_draft_api.save_draft", **dict(draft_args, request_id=str(uuid4())))
        detail = refresh()
        self.assertEqual(detail["run"]["draft"]["content"]["result"], "隔离暂存")
        self.assertFalse(detail["billing"])
        self._interruption(task, key, doctor, detail, perform, Clock)
        Clock.instant = end
        detail = perform(
            "execution_finish",
            detail,
            expected_modified=detail["run"]["execution"]["modified"],
            amount="1",
            unit=detail["run"]["units"][0],
            result="隔离验收",
            reaction="无",
            time_mode="Now",
            draft_revision=saved["draft"]["name"],
        )
        self.assertEqual(detail["run"]["draft"]["status"], "Consumed")
        self.assertFalse(detail["billing"])

        counts = self._counts()
        self.assertEqual((counts["tasks"], counts["Review"]), (1, 1))
        target = "rehab.execution_document_api.register_native"
        args = frappe._dict(
            name=task,
            expected_modified=str(detail["task"]["modified"]),
            therapy_plan=detail["plans"][0]["name"],
            expected_execution_modified=str(detail["run"]["execution"]["modified"]),
            confirmed=True,
        )
        req = Request(EnvironBuilder(path="/api/method/" + target, method="POST").get_environ())
        with (
            patch.object(frappe.local, "request", req, create=True),
            patch.object(frappe.local, "form_dict", args, create=True),
        ):
            result = execute_cmd(target)
        self.assertEqual(result["status"], "Completed")

        self.assertFalse(result["billing_created"])
        self.assertEqual(self._counts()["Review"], 0)
        done = refresh()
        self.assertEqual(done["task"]["status"], "Completed")
        self.assertIn(done["billing"]["state"], {"Pending", "Referred", "NotEnabled", "Blocked"})
        # Start a separate post-treatment instant for the physician's final assessment.
        Clock.instant += timedelta(seconds=1, microseconds=123456)
        return result["therapy_session"]

    def test_inpatient_doctor(self):
        with patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit")):
            self._inpatient_handoff()

    def _inpatient_handoff(self):
        from datetime import timedelta
        from frappe.utils import now_datetime

        now = now_datetime().replace(microsecond=0)
        label = "IP" + uuid4().hex[:9]
        sample = next(
            row for row in rpc("execution_charging.get_queue")["data"] if row["can_review"]
        )
        company = sample["company"]

        def create(doctype, **fields):
            return frappe.get_doc(dict(doctype=doctype, **fields)).insert()

        self.account(PHYSICIAN)
        user = frappe.session.user
        frappe.set_user("Administrator")
        department = create("Medical Department", department=label)
        doctor = create(
            "Healthcare Practitioner",
            first_name=label,
            status="Active",
            rehab_staff_kind="Doctor",
            rehab_staff_company=company,
            user_id=user,
            department=department.name,
            enable_free_follow_ups=0,
        )
        cfg = frappe.db.get_single_value

        def register(dt, field, *args, **kwargs):
            return (
                1
                if (dt, field) == ("Healthcare Settings", "link_customer_to_patient")
                else cfg(dt, field, *args, **kwargs)
            )

        gender = frappe.db.get_value("Gender", {}, "name")
        self.account(BOOKING)
        registrar = frappe.session.user
        frappe.set_user("Administrator")
        nurse = create(
            "Healthcare Practitioner",
            first_name=label + "Nurse",
            status="Active",
            rehab_staff_kind="Nurse",
            rehab_staff_company=company,
            user_id=registrar,
            department=department.name,
            enable_free_follow_ups=0,
        )
        frappe.set_user(registrar)
        with patch.object(frappe.db, "get_single_value", register):
            registration = uuid4().hex
            token = post(
                "patient_registration_console.preview_save",
                values=dict(first_name=label, sex=gender),
                request_id=registration,
                reason="隔离住院建档",
            )["token"]
            patient = post("patient_registration_console.confirm_save", token=token)["name"]
            self.assertEqual(
                rpc("patient_registration_console.get_receipt", request_id=registration)["name"],
                patient,
            )
        frappe.set_user("Administrator")
        self.assertTrue(frappe.db.get_value("Patient", patient, "customer"))
        admission = create(
            "Inpatient Record",
            patient=patient,
            company=company,
            medical_department=department.name,
            primary_practitioner=doctor.name,
            status="Admitted",
            scheduled_date=now.date(),
            admitted_datetime=now - timedelta(minutes=5),
        )
        frappe.db.set_value("Patient", patient, "inpatient_record", admission.name)
        key = "ip:" + admission.name
        frappe.set_user(user)

        def options():
            return rpc("doctor_workstation.get_options")["patient_sources"]

        if done(MARKER):
            self.assertIn("inpatient", {o["kind"] for o in options()})
        elif not any(o["kind"] == "inpatient" for o in options()):
            with self.assertRaises(frappe.PermissionError):
                rpc("doctor_workstation.get_context", key=key)
            frappe.set_user("Administrator")
            frappe.get_doc("User", user).add_roles("Physician")
            frappe.set_user(user)

        choices = rpc(
            "doctor_workstation.get_patient_choices",
            kind="inpatient",
            view="current",
            keyword=patient,
        )

        self.assertIn(patient, {r["patient"] for r in choices["data"]})
        ward, = post("doctor_reception.queue", keyword=patient, kind="inpatient")["rows"]
        self.assertEqual((ward["key"], ward["action"]), (key, "enter"))
        entry=post("ward_intake.board",keyword=patient)["rows"][0]
        self.assertTrue(entry["can_receive"])
        ip=dict(key=key,patient=patient,modified=entry["modified"],request_id=uuid4().hex,mode="床旁康复",reason="隔离核对")
        self.assertEqual(post("ward_intake.receive",**ip)["key"],key)
        self.assertTrue(post("ward_intake.receive",**ip)["replayed"])
        self.assertEqual(post("ward_intake.board",keyword=patient)["rows"][0]["accepted"]["mode"],"床旁康复")
        self.assertEqual(frappe.db.get_value("Inpatient Record",admission.name,"status"),"Admitted")
        with self.assertRaises(frappe.ValidationError):
            post("doctor_reception.start", key=key, patient=patient, modified=str(ward["modified"]))
        visits = rpc("doctor_workstation.get_patient_encounters", patient=patient, kind="inpatient")
        self.assertEqual([r["key"] for r in visits["data"]], [key])
        current = rpc("doctor_workstation.get_context", key=key)
        self.assertTrue(current["can_open"])
        chart = rpc("physician_chart.workspace", key=key, patient=patient)
        self.assertTrue(chart["writable"])
        self.assertEqual(rpc("doctor_pathway.workspace", key=key, patient=patient)["key"], key)
        day = now.date() + timedelta(days=6)
        catalog = rpc(
            "doctor_workstation.references",
            key=key,
            kind="treatment_project",
            care_setting="Inpatient",
            therapy_type=sample["therapy_type"],
        )
        project = next(r for r in catalog if r["value"] == sample["therapy_type"])

        linked = rpc(
            "doctor_workstation.references",
            key=key,
            kind="linked_order_item",
            therapy_type=project["value"],
            care_setting="Inpatient",
        )

        selected = linked[0]
        item = dict(
            kind="Treatment",
            therapy_type=project["value"],
            order_item=selected["value"],
            order_term="Long Term",
            care_setting="Inpatient",
            sessions=5,
            start_date=str(now.date()),
            end_date=str(day),
            notes="隔离站流程验收",
            prescription=dict(
                schema="rehab-prescription-v1",
                **project["duration_defaults"],
                period_kind="Calendar",
                period_days=1,
                period_limit=1,
                gap_minutes=0,
                weekdays=list(range(7)),
                equipment="Optional",
                risk=dict(
                    disposition="Clear",
                    assessed_at=str(now),
                    checks=[dict(key="test", label="隔离测试", result="Clear", finding="")],
                    precautions="",
                ),
            ),
        )
        data = dict(
            key=key,
            source_modified=current["context"]["modified"],
            items=[item],
            request_id=str(uuid4()),
        )
        frappe.db.savepoint("mandatory_review")
        try:
            frappe.set_user("Administrator")
            create(
                "Rehab Order Review Rule",
                rule_name=label,
                company=company,
                enabled=1,
                order_kind="康复医嘱",
                issuing_user=user,
                therapy_type=project["value"],
            )
            self.account(PHYSICIAN)
            reviewer = frappe.session.user
            frappe.set_user("Administrator")
            create(
                "Healthcare Practitioner",
                first_name=label + "B",
                status="Active",
                rehab_staff_kind="Doctor",
                rehab_staff_company=company,
                user_id=reviewer,
                department=department.name,
                enable_free_follow_ups=0,
            )
            frappe.get_doc("User", reviewer).add_roles("Physician")
            create(
                "User Permission",
                user=reviewer,
                allow="Healthcare Practitioner",
                for_value=doctor.name,
                apply_to_all_doctypes=1,
            )
            create(
                "Rehab Individual Authorization",
                account=reviewer,
                function_key="Rehab Clinical Reviewer",
                enabled=1,
                reason="隔离验收复核",
            )
            frappe.clear_cache(user=reviewer)
            frappe.set_user(user)
            requirement = rpc(
                "doctor_workstation.get_review_requirement",
                key=key,
                kind="Treatment",
                therapy_type=project["value"],
                order_item=selected["value"],
            )
            self.assertTrue(requirement["required"])
            reviewed = post(
                "doctor_workstation.save_draft",
                **dict(
                    data, request_id=str(uuid4()), items=[dict(item, clinical_reviewer=reviewer)]
                ),
            )
            check = post(
                "doctor_workstation.preview_submit",
                name=reviewed["name"],
                modified=reviewed["modified"],
            )
            post("doctor_workstation.confirm", token=check["token"], request_id=str(uuid4()))
            pending = rpc("doctor_workstation.get_context", key=key)["records"][0]
            self.assertEqual(pending["status"], "Pending Review")
            self.assertFalse(pending["can_review"])
            decision = dict(
                name=pending["name"],
                doctype="Rehab Order",
                action="review",
                decision="reject",
                modified=pending["modified"],
                reason="隔离验收退回",
            )
            with self.assertRaises(frappe.PermissionError):
                post("doctor_workstation.preview_action", **decision)
            frappe.set_user(reviewer)
            reject = post("doctor_workstation.preview_action", **decision)
            post("doctor_workstation.confirm", token=reject["token"], request_id=str(uuid4()))
            frappe.set_user(user)
            returned = rpc("doctor_workstation.get_context", key=key)["records"][0]
            self.assertEqual(returned["status"], "Rejected")
            self.assertTrue(returned["can_edit"])
        finally:
            frappe.db.rollback(save_point="mandatory_review")
            frappe.set_user(user)
        admission_note = post(
            "physician_chart.save",
            key=key,
            patient=patient,
            client_id=uuid4().hex,
            expected=0,
            title="住院康复首次记录",
            html="<p>隔离入科记录</p>",
            complete=True,
            refs=[],
        )
        self.assertEqual(admission_note["status"], "Completed")
        prepared = self._prepare_ward(
            create, user, doctor, label, company, department, patient, key, project, now, day
        )
        data.update(
            items=[dict(item, plan_ref=prepared.plan_ref)],
            source_modified=rpc("doctor_workstation.get_context", key=key)["context"]["modified"],
        )
        draft = post("doctor_workstation.save_draft", **data)

        self.assertEqual(post("doctor_workstation.save_draft", **data)["name"], draft["name"])
        preview = post(
            "doctor_workstation.preview_submit", name=draft["name"], modified=draft["modified"]
        )

        request = str(uuid4())
        result = post("doctor_workstation.confirm", token=preview["token"], request_id=request)

        result2 = post("doctor_workstation.confirm", token=preview["token"], request_id=request)

        self.assertEqual(result["name"], result2["name"])
        orders = frappe.get_all(
            "Rehab Order",
            filters={"patient": patient, "inpatient_record": key[3:]},
            fields=["status", "name"],
        )

        current = rpc("doctor_workstation.get_context", key=key)

        self.assertEqual([r.status for r in orders], ["Authorized"])
        order = orders[0].name
        (active,) = [r for r in current["records"] if r["name"] == order]
        self.assertEqual(frappe.db.get_value("Rehab Order", order, "order_term"), "Long Term")
        opening = rpc("doctor_workstation.get_order", name=order, doctype="Rehab Order")[
            "opening_sources"
        ][0]
        self.assertEqual(opening["plans"][0]["name"], prepared.plan_ref["plan"])
        self.assertEqual(opening["plans"][0]["episode"], prepared.episode["name"])
        self.assertTrue(active["can_stop"])
        # A separate draft can be withdrawn without invalidating the signed order.
        spare = post(
            "doctor_workstation.save_draft", **dict(data, items=[item], request_id=str(uuid4()))
        )
        cancel = post(
            "doctor_workstation.preview_action",
            name=spare["name"],
            doctype="Rehab Clinical Workspace",
            action="cancel",
            reason="隔离验收撤销",
            modified=spare["modified"],
        )
        self.assertEqual(
            post("doctor_workstation.confirm", token=cancel["token"], request_id=str(uuid4()))[
                "status"
            ],
            "Cancelled",
        )
        self.assertEqual(frappe.db.get_value("Rehab Order", order, "status"), "Authorized")
        refs = rpc("physician_chart.references", patient=patient, key=key, kind="order")["rows"]
        note = post(
            "physician_chart.save",
            patient=patient,
            key=key,
            client_id=uuid4().hex,
            expected=0,
            title="住院康复病历",
            html="<p>隔离验收</p>",
            complete=True,
            refs=[{f: refs[0][f] for f in ("name", "stamp", "kind")}],
        )
        self.assertEqual(note["status"], "Completed")
        episode, session, therapist = self._ward_session(
            create, user, doctor, nurse, label, company, department, patient, key, project, order, now, prepared
        )
        now = now_datetime().replace(microsecond=0)
        effective = now + timedelta(minutes=5)
        stop = dict(
            name=order,
            doctype="Rehab Order",
            modified=str(frappe.db.get_value("Rehab Order", order, "modified")),
            action="stop",
            reason="隔离验收停止",
            effective_at=str(effective),
        )
        preview = post("doctor_workstation.preview_action", **stop)
        confirmed = dict(token=preview["token"], request_id=str(uuid4()))
        result = post("doctor_workstation.confirm", **confirmed)
        self.assertEqual(post("doctor_workstation.confirm", **confirmed)["name"], result["name"])
        with self.assertRaisesRegex(frappe.ValidationError, "已有停止登记"):
            post("doctor_workstation.preview_action", **stop)
        for clock, expected in ((now, "Scheduled"), (effective, "Stopped")):
            with patch("rehab.doctor_workstation.now_datetime", return_value=clock):
                record = next(
                    r
                    for r in rpc("doctor_workstation.get_context", key=key)["records"]
                    if r["name"] == order
                )
                detail = rpc("doctor_workstation.get_order", name=order, doctype="Rehab Order")[
                    "row"
                ]
                course = rpc(
                    "patient_course_console.workspace", patient=patient, encounter_key=key
                )["orders"][0]
                for row in (record, detail, course):
                    self.assertEqual(row["stop_state"], expected)
                    self.assertEqual(row["stop_at"], str(effective))
                    self.assertNotIn("paused_by", row)
                self.assertFalse(record["can_stop"] or detail["can_stop"])
                self.assertEqual(record["status"], "Authorized")
        self.assertEqual(frappe.db.count("Rehab Treatment Hold", {"rehab_order": order}), 1)
        # Move the isolated hospital clock beyond the stop, without changing system time.
        from frappe.utils import data as virtual_clock

        virtual_clock.datetime.datetime.instant = effective + timedelta(
            minutes=1, microseconds=123456
        )
        now = now_datetime().replace(microsecond=0)
        params = dict(patient=patient, key=key, episode=episode["name"])

        def outcome(action, **fields):
            return post(
                "patient_outcome_console.apply",
                patient=patient,
                encounter=key,
                episode=episode["name"],
                action=action,
                confirmed=True,
                request=str(uuid4()),
                **fields,
            )

        for stage in ("Interim", "Final"):
            virtual_clock.datetime.datetime.instant += timedelta(seconds=1)
            self._assess(create, label + stage, key, patient, doctor, therapist, day, now, stage)
        reports = rpc("doctor_pathway.workspace", **params)["reports"]
        self.assertEqual({r["stage"] for r in reports}, {"Initial", "Interim", "Final"})
        mid = next(r["name"] for r in reports if r["stage"] == "Interim")
        self.assertEqual(rpc("doctor_pathway.workspace", **params)["interim"]["reports"], [])
        with self.assertRaises(frappe.ValidationError):
            rpc("interim_review.view", **params, assessment=mid)
        for report in reports:
            outcome("link_assessment", name=report["name"])
        self.assertEqual(rpc("doctor_pathway.workspace", **params)["interim"]["reports"], [mid])
        review = rpc("interim_review.view", **params, assessment=mid)
        self.assertEqual(review["comparison"]["current"]["name"], mid)
        summary = outcome(
            "save_summary",
            title=label,
            summary=dict(
                assessment="隔离终评",
                goals="隔离目标",
                treatment="隔离经过",
                outcome="隔离结论",
                followup="隔离交接",
            ),
        )
        outcome("archive_summary", name=summary["name"], revision=summary["revision"])
        latest = rpc("doctor_pathway.workspace", **params)
        outcome("close", reason="隔离验收", expected=latest["episodes"][0]["modified"])
        self.assertEqual(
            rpc("doctor_pathway.workspace", **params)["episodes"][0]["status"], "Closed"
        )
        with self.assertRaises(frappe.ValidationError):
            post_fields("patient_v7_api.followup_context", patient=patient, encounter=key)
        # Hospital admission and discharge are native source fixtures. Exercise the handoff via RPC.
        frappe.set_user("Administrator")
        frappe.db.set_value(
            "Inpatient Record", admission.name, dict(status="Discharged", discharge_datetime=now)
        )
        frappe.db.set_value("Patient", patient, "inpatient_record", None)
        frappe.set_user(user)
        historical = rpc("doctor_workstation.get_context", key=key)
        self.assertFalse(historical["can_open"])
        self.assertFalse(rpc("physician_chart.workspace", key=key, patient=patient)["writable"])
        rules = dict(
            schema="rehab-followup-v1",
            mode="Fixed",
            interval_days=7,
            repeat_count=1,
            nodes=[],
            questions=[dict(key="q01", label="隔离验收", kind="YesNo", required=True, choices=[])],
        )
        opts = post_fields("followup_workspace_api.options")
        self.assertTrue(opts["can_review"])
        self.assertTrue(opts["source_read_allowed"])
        template = post_fields("followup_workspace_api.command", action="create_template", request_id=uuid4().hex,
            data=dict(company=company, title=label, followup_type=label, rules=rules, reference="隔离验收"))["result"]["template"]
        self.assertEqual(template["status"], "Draft")
        self.assertTrue(post_fields("followup_workspace_api.detail", doctype="Rehab Followup Template",
                                   name=template["name"])["can_publish"])
        post_fields("followup_workspace_api.command", action="change_template", request_id=uuid4().hex,
            data=dict(name=template["name"], expected_modified=str(template["modified"]), action="publish", reason="隔离验收"))
        self.assertIn(template["name"], [item["name"] for item in post_fields(
            "followup_workspace_api.queue", view="templates", values={"status":"Published", "search":label})["rows"]])
        follow = post_fields("patient_v7_api.followup_context", patient=patient, encounter=key)
        self.assertEqual(follow["source"]["inpatient_record"], admission.name)
        self.assertIn(template["name"], [o["name"] for o in follow["options"]["templates"]])
        self.assertIn(
            (user, PHYSICIAN), [(o["name"], o["role"]) for o in follow["options"]["assignees"]]
        )
        fields = dict(
            patient=patient,
            encounter=key,
            title=label,
            template=template["name"],
            starts_on=str(now.date()),
            assigned_to=user,
            assigned_role=PHYSICIAN,
            contact_basis="仅隔离验收，不联系患者",
        )
        result = post_fields(
            "patient_v7_api.command", action="followup_create", request=str(uuid4()), data=fields
        )

        self.assertTrue(result["created"])
        self.assertEqual(result["status"], "Draft")
        self.assertEqual(
            frappe.db.get_value("Rehab Followup Plan", result["name"], "inpatient_record"),
            admission.name,
        )
        self.assertFalse(rpc("doctor_pathway.workspace", key=key, patient=patient)["editable"])
        self._followup_cycle(result["name"], user, now)
        frappe.set_user("Administrator")
        board = rpc("department_quality.get_board", company=admission.company, department=admission.medical_department)
        self.assertEqual(board["inpatient"]["state"], "ok")
        # The ward fixture intentionally uses different published scales.
        self.assertEqual(board["outcomes"]["data"]["unmatched"], 1)
        self.assertEqual(board["outcomes"]["data"]["scales"], [])
        self.assertGreaterEqual(board["inpatient"]["data"]["completed"], 1)
        flow = rpc(
            "department_quality.get_flow",
            company=admission.company,
            department=admission.medical_department,
            days=30,
        )
        for area, state in (
            ("inpatient", "linked"),
            ("baseline", "assessed"),
            ("planning", "planned"),
            ("execution", "submitted"),
            ("booking", "completed"),
            ("closure", "closed"),
            ("outcome", "documented"),
            ("inpatientContact", "contacted"),
            ("billing", "pending"),
        ):
            self.assertEqual(flow["stages"][area]["state"], "ok")
            self.assertGreaterEqual(
                sum(d["counts"][state] for d in flow["stages"][area]["data"]), 1
            )
        self._verify_course_session(patient, key, episode["name"], order, session)
        self._check_cashier_cycle(session)

    def _outpatient_cycle(self, scope):
        from frappe.utils import now_datetime
        actor = frappe.session.user
        state = rpc("outpatient_followup.workspace", **scope)
        self.assertIsNone(state["plan"])
        today = state["now"][:10]
        def change(action, **fields):
            plan = state["plan"] or {}
            params = dict(**scope, version=state["modified"], expected=plan.get("modified"),
                          action=action, fields=fields, request=uuid4().hex)
            result = post("outpatient_followup.change", **params)
            self.assertEqual(post("outpatient_followup.change", **params)["history"], result["history"])
            return result

        state = change("draft", title="门诊随访", purpose="核对目标", basis="隔离验收", due_on=today)
        self.assertEqual(state["plan"]["status"], "Draft")
        with self.assertRaises(frappe.ValidationError):
            change("activate", confirmed=False)
        state = change("activate", confirmed=True)
        self.assertIn(scope["episode"], [r["episode"] for r in rpc("outpatient_followup.inbox")["rows"]])
        badge = rpc("outpatient_followup.inbox", summary=1)
        self.assertEqual(badge["total"], rpc("outpatient_followup.inbox")["total"])
        self.assertEqual(badge["rows"], [])
        self.assertFalse(frappe.has_permission("Rehab Outpatient Followup", "read"))
        with self.assertRaises(frappe.ValidationError):
            change("close", reason="任务未处理")
        self.account(THERAPIST)
        with self.assertRaises(frappe.PermissionError):
            rpc("outpatient_followup.workspace", **scope)
        frappe.set_user(actor)
        values = dict(performed_at=str(now_datetime()), method="Telephone", outcome="Completed",
                      respondent="Patient", identity_confirmed=True, relationship="", answers={},
                      summary="隔离验收", needs_action="Yes", action_plan="复诊核对", early_reason="",
                      revisit_on=today, home=dict(program="记录内容", precautions="注意事项", feedback=""))
        state = change("contact", values=values, next_on=None, confirmed=True)
        self.assertEqual(state["history"][0]["values"]["home"]["program"], "记录内容")
        self.assertEqual(state["plan"]["revisit_on"], today)
        self.assertIsNone(state["plan"]["due_on"])
        with self.assertRaises(frappe.ValidationError):
            change("review", reason="核对", encounter=scope["encounter"][3:])
        state = change("review", reason="已核对安排", encounter="")
        self.assertFalse(state["history"][0]["visit_checked"])
        state = change("close", reason="隔离验收")
        self.assertEqual(state["plan"]["status"], "Closed")
        self.assertEqual([r["sequence"] for r in state["history"]], [5, 4, 3, 2, 1])
        self.assertIsNone(state["masked_phone"])
        self.assertNotIn(scope["episode"], [r["episode"] for r in rpc("outpatient_followup.inbox")["rows"]])
        self.assertEqual(badge["total"]-1, rpc("outpatient_followup.inbox", summary=1)["total"])

    def _followup_cycle(self, name, user, now):
        from frappe.utils import now_datetime

        def command(operation, **values):
            return post_fields("followup_workspace_api.command", action=operation,
                               data=values, request_id=uuid4().hex)["result"]

        def inbox(**params):
            return post_fields("followup_workspace_api.inbox", **params)

        def version(row):
            return dict(name=row["name"], expected_modified=str(row["modified"]))

        plan = rpc("followup_workspace_api.detail", doctype="Rehab Followup Plan", name=name)
        self.assertEqual(plan["tasks"], [])
        self.assertTrue(plan["capabilities"]["can_confirm"])
        with self.assertRaises(frappe.ValidationError):
            command("activate_plan", **version(plan["plan"]), confirmation="隔离验证", contact_confirmed=0)
        activation = dict(action="activate_plan", request_id=uuid4().hex,
                          data=dict(**version(plan["plan"]), confirmation="隔离验证", contact_confirmed=1))
        pending = post_fields("followup_workspace_api.command", **activation)["result"]
        retry = post_fields("followup_workspace_api.command", **activation)
        self.assertEqual(retry["result"]["tasks"], pending["tasks"])
        task, = pending["tasks"]
        self.assertEqual(task["assigned_to"], user)
        self.assertIn(task["name"], [row["name"] for row in inbox(bucket="due")["rows"]])
        detail = rpc("followup_workspace_api.detail", doctype="Rehab Followup Task", name=task["name"])
        self.assertTrue(detail["capabilities"]["can_record"])
        values = dict(performed_at=str(now_datetime()), method="Telephone", outcome="NoAnswer",
                      respondent="NotReached", identity_confirmed=False, relationship="", answers={},
                      summary="隔离验收", needs_action="NotAssessed", action_plan="", early_reason="")
        record = command("save_record", followup_task=task["name"], values=values)["record"]
        command("submit_record", **version(record))
        self.assertEqual(frappe.db.get_value("Rehab Followup Task", task["name"], "status"), "Pending")
        values.update(outcome="Completed", respondent="Patient", identity_confirmed=True, answers={"q01": False},
                      needs_action="Yes", action_plan="隔离复诊核对", revisit_on=str(now.date()),
                      home=dict(program="实际指导", precautions="注意事项", feedback="已复述"))
        record = command("save_record", followup_task=task["name"], values=values)["record"]
        self.assertNotIn(record["name"], [r["record_name"] for r in inbox(bucket="revisit")["rows"]])
        saved = command("submit_record", **version(record))
        self.assertFalse(saved["values"]["answers"]["q01"])
        self.assertEqual(saved["values"]["revisit_on"], str(now.date()))
        self.assertEqual(saved["values"]["home"], values["home"])
        self.assertIn(record["name"], [r["record_name"] for r in inbox(bucket="today")["rows"]])
        for bucket in ("overdue", "week"):
            self.assertNotIn(record["name"], [r["record_name"] for r in inbox(bucket=bucket)["rows"]])
        self.assertEqual(inbox(summary=1)["rows"], [])
        command("close_plan", **version(pending["plan"]), action="close", reason="隔离闭环")
        reminders = inbox(bucket="revisit")
        self.assertGreaterEqual(reminders["due"], 1)
        self.assertIn(record["name"], [row["record_name"] for row in reminders["rows"]])
        self.account(PHYSICIAN)
        if done(MARKER):
            self.assertNotIn(record["name"], [r["record_name"] for r in inbox()["rows"]])
        with self.assertRaises(frappe.PermissionError):
            command("resolve_revisit", **version(saved["record"]), reason="非本人")
        self.account(THERAPIST)
        with self.assertRaises(frappe.PermissionError):
            command("resolve_revisit", **version(saved["record"]), reason="越权")
        frappe.set_user(user)
        reviewed = command("resolve_revisit", **version(saved["record"]), reason="已核对")
        self.assertEqual(reviewed["revisit_review"]["reason"], "已核对")
        self.assertEqual(saved["record"]["content_digest"], reviewed["record"]["content_digest"])
        self.assertNotIn(record["name"], [r["record_name"] for r in inbox()["rows"]])
        with self.assertRaises(frappe.ValidationError):
            command("resolve_revisit", **version(saved["record"]), reason="重复")

        original = plan["plan"]
        second = command("create_plan", inpatient_record=original["inpatient_record"],
                         title=original["title"], followup_type=original["followup_type"],
                         starts_on=str(original["starts_on"]), assigned_to=user, assigned_role=PHYSICIAN,
                         rules=plan["policy"]["rules"], reference="隔离核对",
                         contact_basis="隔离验证", template=plan["policy"]["template"]["name"])
        second = command("activate_plan", **version(second["plan"]), confirmation="隔离验证", contact_confirmed=1)
        task, = second["tasks"]
        values["performed_at"] = str(now_datetime())
        record = command("save_record", followup_task=task["name"], values=values)["record"]
        archived = command("submit_record", **version(record))["record"]
        self.assertIn(archived["name"], [r["record_name"] for r in inbox()["rows"]])
        command("close_plan", **version(second["plan"]), action="withdraw", reason="停止本次联系")
        self.assertNotIn(archived["name"], [r["record_name"] for r in inbox()["rows"]])
        with self.assertRaises(frappe.PermissionError):
            command("resolve_revisit", **version(archived), reason="已撤回")

    def _ward_plan(self, practitioner, create, doctor, source, episode, project, now, day, team):
        """Use the actual inpatient baseline and an independently authorized reviewer."""
        from datetime import timedelta

        path = dict(patient=source["patient"], key=source["encounter_key"], episode=episode["name"])
        snapshot = rpc("doctor_pathway.workspace", **path)
        self.assertEqual(snapshot["chart"]["completed"], 1)
        (baseline,) = snapshot["reports"]
        self.assertEqual(baseline["stage"], "Initial")
        post(
            "patient_course_console.save_goal",
            **source,
            episode=episode["name"],
            request=str(uuid4()),
            goal=dict(
                title="住院隔离目标",
                goal_type="Short Term",
                description="核对住院基线",
                baseline=baseline["name"],
                method="评估",
                due_on=str(day),
                baseline_observation="初评记录",
                target="复评核对",
            ),
        )
        (goal,) = rpc("doctor_pathway.workspace", **path)["goals"]
        window = dict(starts_on=str(now.date()), ends_on=str(day))
        line = dict(
            therapy_type=project["value"],
            sessions=5,
            **window,
            team=team,
            responsible_role="Rehab Therapist",
            purpose="隔离验收",
            resource="项目资质",
            frequency="每天一次",
            goal_ids=[goal["name"]],
            schedule=dict(
                period_kind="Calendar",
                period_days=1,
                period_limit=1,
                planned_duration=project["duration_defaults"]["planned_duration"],
            ),
        )
        plan = dict(
            title="住院隔离方案",
            goals=[goal["name"]],
            items=[line],
            **window,
            review_on=str(now.date() + timedelta(days=1)),
            assessment=baseline["name"],
        )
        saved = post(
            "doctor_pathway.change", **path, action="plan_save", plan=plan, request=str(uuid4())
        )
        reviewer = practitioner(PHYSICIAN, "Doctor").user_id
        frappe.get_doc("User", reviewer).add_roles("Physician")
        create(
            "User Permission",
            user=reviewer,
            allow="Healthcare Practitioner",
            for_value=doctor.name,
            apply_to_all_doctypes=1,
        )
        for grant in ("Rehab Clinical Reviewer", "Rehab Auditor"):
            create(
                "Rehab Individual Authorization",
                account=reviewer,
                function_key=grant,
                enabled=1,
                reason="隔离住院复核",
            )
        frappe.clear_cache(user=reviewer)
        frappe.set_user(doctor.user_id)
        submitted = post(
            "doctor_pathway.change",
            **path,
            action="plan_submit",
            name=saved["name"],
            modified=saved["modified"],
            reviewer=reviewer,
            request=str(uuid4()),
        )
        frappe.set_user(reviewer)
        try:
            result = post(
                "doctor_pathway.change",
                **path,
                action="plan_review",
                decision="approve",
                name=saved["name"],
                modified=submitted["modified"],
                note="隔离核对",
                request=str(uuid4()),
            )
            self.assertEqual(result["status"], "Effective")
        finally:
            frappe.set_user(doctor.user_id)
        self.assertEqual(frappe.db.count("Rehab Order", {"patient": path["patient"]}), 0)
        (approved,) = rpc("doctor_pathway.workspace", **path)["plans"]
        return dict(
            plan=approved["name"], episode=episode["name"], line=1, modified=approved["modified"]
        )

    def _prepare_ward(
        self, create, user, doctor, label, company, dept, patient, key, project, now, day
    ):

        def practitioner(job, kind):
            self.account(job)
            account = frappe.session.user
            frappe.set_user("Administrator")
            return create(
                "Healthcare Practitioner",
                first_name=label + kind,
                status="Active",
                rehab_staff_kind=kind,
                rehab_staff_company=company,
                user_id=account,
                department=dept.name,
                enable_free_follow_ups=0,
            )

        lead = practitioner(LEAD, "Other").user_id
        therapist = practitioner(THERAPIST, "Therapist").user_id
        self.account(ADMIN)
        room = post(
            "resource_console.save_room",
            values=dict(
                resource_name=label,
                display_label=label,
                company=company,
                department=dept.name,
                enabled=1,
            ),
        )["name"]
        team = post(
            "team_console.save_team",
            company=company,
            department=dept.name,
            team_name=label,
            team_lead=therapist,
            members=[dict(therapist=therapist, member_role="Member", valid_from=str(now.date()))],
            enabled=1,
            reason="隔离站业务验收",
        )["name"]

        frappe.set_user(user)
        source = dict(patient=patient, encounter_key=key)
        episode = post(
            "patient_course_console.create",
            **source,
            request=str(uuid4()),
            title=label,
            team=team,
            starts_on=str(now.date()),
            ends_on=str(day),
            indication="隔离验收",
        )
        self._assess(create, label, key, patient, doctor, therapist, day, now)
        plan_ref = self._ward_plan(
            practitioner, create, doctor, source, episode, project, now, day, team
        )
        return frappe._dict(
            episode=episode, plan_ref=plan_ref, team=team, room=room, lead=lead, therapist=therapist
        )

    def _ward_session(
        self,
        create,
        user,
        doctor,
        nurse,
        label,
        company,
        dept,
        patient,
        key,
        project,
        order,
        now,
        prepared,
    ):
        from datetime import timedelta

        episode, team, room = prepared.episode, prepared.team, prepared.room
        lead, therapist = prepared.lead, prepared.therapist
        source = dict(patient=patient, encounter_key=key)
        if not done(MARKER):
            frappe.set_user("Administrator")
            frappe.get_doc("User", user).add_roles("Healthcare Administrator")
            frappe.set_user(user)
        else:
            self.assertNotIn("Physician",frappe.get_roles())
            self.assertNotIn("Healthcare Administrator",frappe.get_roles())
        linked = post(
            "patient_course_console.attach_order",
            **source,
            episode=episode["name"],
            order=order,
            modified=str(frappe.db.get_value("Rehab Order", order, "modified")),
            request=str(uuid4()),
        )
        self.assertEqual(linked["order"], order)
        if done(MARKER):
            self._check_visit_scope(key, linked["name"], user)
        day = now.date() + timedelta(days=1)
        frappe.set_user(lead)
        self._schedule_order(label, company, dept, day, therapist, team, project, order)

        frappe.set_user(nurse.user_id)
        slots = post(
            "booking_console.slots", name=order, date=str(day), room=room, therapist=therapist
        )
        self.assertTrue(slots["slots"])
        selected = slots["slots"][0]
        values = dict(
            rehab_order=order,
            assigned_to=therapist,
            starts_at=selected["starts_at"],
            ends_at=selected["ends_at"],
            room=room,
            equipment_list=[],
            collaborators=[],
            therapy_team=team,
            risk_acknowledged=1,
            request_id=str(uuid4()),
        )
        booking = post("booking_console.create", **values)
        task = booking["task"]["name"]
        self.assertFalse(booking["reused"])
        retry = post("booking_console.create", **values)
        self.assertTrue(retry["reused"])
        self.assertEqual(task, retry["task"]["name"])
        frappe.set_user(therapist)
        if done(MARKER):
            from rehab.clinical_job_scope import verify_task_admission
            self.assertFalse(frappe.has_permission("Inpatient Record","read",doc=key[3:]))
            task_doc = frappe.get_doc("Rehab Treatment Task",task)
            order_doc = frappe.get_doc("Rehab Order",order)
            self.assertTrue(verify_task_admission(task_doc,order_doc))
            self.account(THERAPIST)
            self.assertFalse(verify_task_admission(task_doc,order_doc))
            # A stale/forged in-memory assignee still cannot pass the database check.
            task_doc.assigned_to = frappe.session.user
            self.assertFalse(verify_task_admission(task_doc, order_doc))
            with self.assertRaises(frappe.PermissionError):
                rpc("therapist_console.detail",name=task)
            frappe.set_user(therapist)
        elif not frappe.has_permission("Inpatient Record", "read", doc=key[3:]):
            blocked = rpc("therapist_console.detail", name=task)
            self.assertFalse(blocked["can_arrive"])
            self.assertIn("Inpatient Record", blocked["arrival_blocker"])
            frappe.set_user("Administrator")
            # The disposable therapist may read the test physician's admission only.
            create(
                "User Permission",
                user=therapist,
                allow="Healthcare Practitioner",
                for_value=doctor.name,
                applicable_for="Inpatient Record",
                apply_to_all_doctypes=0,
            )
            # Isolated, read-only native permission supplied by the test hospital.
            role = create("Role", role_name="QA-read-" + label)
            create(
                "Custom DocPerm",
                parent="Inpatient Record",
                parenttype="DocType",
                parentfield="permissions",
                permlevel=0,
                role=role.name,
                read=1,
            )
            create(
                "User Permission",
                user=therapist,
                allow="Inpatient Record",
                for_value=key[3:],
                applicable_for="Inpatient Record",
                apply_to_all_doctypes=0,
            )
            frappe.get_doc("User", therapist).add_roles(role.name)
            frappe.clear_cache(doctype="Inpatient Record")
            frappe.clear_cache(user=therapist)
            frappe.set_user(therapist)
            frappe.get_meta("Inpatient Record", cached=False)
            self.assertTrue(frappe.has_permission("Inpatient Record", "read", doc=key[3:]))
            self.assertNotIn("Physician", frappe.get_roles())
        session = self._execute_appointment(task, patient, episode, key, label, selected, user)
        self.assertEqual(frappe.db.get_value("Therapy Session", session, "rehab_order"), order)
        frappe.set_user("Administrator")
        registered = next(
            r
            for r in rpc("doctor_workstation.get_context", key=key)["records"]
            if r["name"] == order
        )
        self.assertEqual(registered["progress"]["completed"], 1)
        self.assertEqual(registered["progress"]["remaining"], 4)
        frappe.set_user(user)
        return episode, session, therapist

    def _schedule_order(
        self, label, company, dept, day, therapist, team, project, order, alternate=None, days=1
    ):
        from datetime import timedelta
        dates = [day + timedelta(days=i) for i in range(days)]
        plan = post(
            "roster_console.save_plan",
            plan_title=label,
            company=company,
            department=dept.name,
            starts_on=str(day),
            ends_on=str(dates[-1]),
            people=[dict(therapist=therapist, evidence="隔离站模拟资质")],
            slots=[
                dict(
                    weekday=shift.weekday(),
                    start="08:00",
                    end="17:00",
                    kind="Work",
                    projects=[project["value"]],
                ) for shift in dates
            ],
            reason="隔离站业务验收",
        )

        preview = post(
            "roster_console.preview_generation",
            name=plan["name"],
            modified=plan["modified"],
            starts_on=str(day),
            ends_on=str(dates[-1]),
            therapists=[therapist],
            reason="隔离站业务验收",
        )

        self.assertTrue(preview["can_confirm"])
        generated = post("roster_console.confirm_generation", token=preview["token"])

        self.assertEqual(
            generated, post("roster_console.confirm_generation", token=preview["token"])
        )
        queue = rpc("dispatch_console.get_orders", keyword=order)

        row = next(r for r in queue["data"] if r["name"] == order)
        self.assertTrue(row["can_assign"])
        effective = str(day) + " 08:00:00"
        people = rpc("dispatch_console.people", name=order, team=team, effective_from=effective)

        self.assertEqual(
            {p["value"] for p in people}, {therapist, alternate} if alternate else {therapist}
        )
        preview = post(
            "dispatch_console.preview_change",
            name=order,
            modified=row["modified"],
            assignment_token=row["assignment_token"],
            action="assign",
            team=team,
            therapist=therapist,
            effective_from=effective,
            reason="隔离站业务验收",
        )
        posted = post("dispatch_console.confirm_change", token=preview["token"])
        self.assertEqual(posted["action"], "assign")
        return effective, next(p for p in people if p["value"] == therapist)

    def _check_visit_scope(self, key, plan_name, user):
        """Even wider native practitioner link permissions may not expose another physician's work."""
        dt = "Inpatient Record" if key.startswith("ip:") else "Patient Encounter"
        visit = frappe.get_doc(dt, key[3:])
        plan = frappe.get_doc("Therapy Plan", plan_name)
        self.assertFalse(
            set(frappe.get_roles()).intersection({"Physician", "Healthcare Administrator"})
        )
        self.assertTrue(frappe.has_permission(dt, "read", doc=visit))
        course = rpc("patient_course_console.workspace", patient=visit.patient, encounter_key=key)
        self.assertIn(plan_name, [p for row in course["orders"] for p in row["plans"]])
        self.assertTrue(frappe.has_permission("Therapy Plan", "read", doc=plan))
        for dtype, document in ((dt, visit), ("Therapy Plan", plan)):
            self.assertEqual(
                frappe.get_list(dtype, filters={"name": document.name}, pluck="name"),
                [document.name],
            )
        with self.assertRaises(frappe.PermissionError):
            from rehab.clinical_job_scope import enable

            enable()
        self.assertFalse(frappe.has_permission("Therapy Plan", "write", doc=plan))
        self.assertFalse(frappe.has_permission("Therapy Plan", "create", doc=frappe.copy_doc(plan)))
        if key.startswith("ip:"):
            self.assertFalse(frappe.has_permission(dt, "write", doc=visit))
        else:
            self.assertTrue(frappe.has_permission(dt, "submit", doc=visit))
            self.assertFalse(frappe.has_permission(dt, "cancel", doc=visit))
        self.account(PHYSICIAN)
        other = frappe.session.user
        frappe.set_user("Administrator")
        frappe.get_doc(
            dict(
                doctype="Healthcare Practitioner",
                first_name="QA" + uuid4().hex[:9],
                user_id=other,
                rehab_staff_company=visit.company,
                department=visit.medical_department,
                status="Active",
                rehab_staff_kind="Doctor",
                enable_free_follow_ups=0,
            )
        ).insert()
        frappe.get_doc(
            dict(
                doctype="User Permission",
                user=other,
                allow="Healthcare Practitioner",
                for_value=plan.practitioner,
                apply_to_all_doctypes=1,
            )
        ).insert()
        frappe.clear_cache(user=other)
        frappe.set_user(other)
        try:
            for dtype, document in ((dt, visit), ("Therapy Plan", plan)):
                self.assertFalse(frappe.has_permission(dtype, "read", doc=document))
                self.assertEqual(
                    frappe.get_list(dtype, filters={"name": document.name}, pluck="name"), []
                )
            if dt == "Patient Encounter":
                self.assertFalse(frappe.has_permission(dt, "submit", doc=visit))
            with self.assertRaises(frappe.PermissionError):
                rpc("doctor_workstation.get_context", key=key)
            with self.assertRaises(frappe.PermissionError):
                rpc("patient_course_console.workspace", patient=visit.patient, encounter_key=key)
        finally:
            frappe.set_user(user)
