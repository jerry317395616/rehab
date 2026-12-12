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

    def _check_cashier_cycle(self, only_session=None):
        queue = rpc("execution_charging.get_queue", keyword=only_session or "")["data"]
        source = next((row for row in queue if row["can_review"]
                       and (not only_session or row["name"] == only_session)), None)
        if only_session:
            self.assertIsNotNone(source, "The same completed session must be billable")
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

    def test_intake_handoff(self):
        with patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit")):
            self._handoff()

    def _handoff(self):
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
        appointment = create("Appointment Type", appointment_type=label, default_duration=20)
        gender = frappe.db.get_value("Gender", {}, "name")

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
            enrolled, receipt = save("patient_registration_console", dict(first_name=label, sex=gender))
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
        rows = rpc("patient_visit_console.get_visits", patient=patient)["data"]
        self.assertIn(key, {r["key"] for r in rows})
        self.assertFalse(rows[0]["can_complete"])
        self.assertNotIn("completion_blocker", rows[0])
        with self.assertRaises(frappe.PermissionError):
            rpc("doctor_workstation.get_context", key=key)
        frappe.set_user(doctor.user_id)
        choices = rpc("doctor_workstation.get_patient_choices", keyword=patient)["data"]

        self.assertIn(patient, {r["patient"] for r in choices})
        rows = rpc("doctor_workstation.get_patient_encounters", patient=patient)["data"]
        self.assertEqual([r["key"] for r in rows], [key])
        current = rpc("doctor_workstation.get_context", key=key)

        self.assertTrue(current["can_open"])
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
        data = dict(
            key=key, source_modified=current["context"]["modified"], items=[item], request_id=str(uuid4())
        )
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
        therapist = practitioner(THERAPIST, "Therapist").user_id
        lead = practitioner(LEAD, "Other").user_id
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
            members=[dict(therapist=therapist, member_role="Member", valid_from=str(now.date()))],
            enabled=1,
            reason="隔离站业务验收",
        )["name"]

        frappe.set_user(doctor.user_id)
        source = dict(patient=patient, encounter_key=key)
        course = rpc("patient_course_console.workspace", **source)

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

        preview = post("patient_visit_console.preview_complete", **finish)
        completed = post("patient_visit_console.confirm_complete", token=preview["token"])
        self.assertEqual(completed["key"], key)

        frappe.set_user(lead)
        plan = post(
            "roster_console.save_plan",
            plan_title=label,
            company=company,
            department=dept.name,
            starts_on=str(day),
            ends_on=str(day),
            people=[dict(therapist=therapist, evidence="隔离站模拟资质")],
            slots=[
                dict(
                    weekday=day.weekday(), start="08:00", end="17:00", kind="Work", projects=[project["value"]]
                )
            ],
            reason="隔离站业务验收",
        )

        preview = post(
            "roster_console.preview_generation",
            name=plan["name"],
            modified=plan["modified"],
            starts_on=str(day),
            ends_on=str(day),
            therapists=[therapist],
            reason="隔离站业务验收",
        )

        self.assertTrue(preview["can_confirm"])
        generated = post("roster_console.confirm_generation", token=preview["token"])

        self.assertEqual(generated, post("roster_console.confirm_generation", token=preview["token"]))
        queue = rpc("dispatch_console.get_orders", keyword=order)

        row = next(r for r in queue["data"] if r["name"] == order)
        self.assertTrue(row["can_assign"])
        effective = str(day) + " 08:00:00"
        people = rpc("dispatch_console.people", name=order, team=team, effective_from=effective)

        self.assertEqual([p["value"] for p in people], [therapist])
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

        frappe.set_user(nurse.user_id)
        due = rpc("booking_console.pending_orders", keyword=order)

        planning = rpc("booking_console.planning", name=order, date=str(day))

        self.assertEqual(due["total"], 1)
        self.assertFalse(planning["booking_error"])
        slots = post("booking_console.slots", name=order, date=str(day), room=room, therapist=therapist)

        self.assertTrue(slots["slots"])
        self.assertEqual(people[0].get("first_gap"), slots["slots"][0]["starts_at"])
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
        tasks = rpc("therapist_console.queue", date=str(day), scope="mine")["data"]

        self.assertEqual([t["name"] for t in tasks], [task])
        detail = rpc("therapist_console.detail", name=task)

        self.assertFalse(detail["can_arrive"])
        session = self._execute_appointment(task, patient, episode, key, label, selected)
        frappe.set_user("Administrator")
        self._check_cashier_cycle(session)

    def _execute_appointment(self, task, patient, episode, key, label, selected):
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

        self.assertTrue(detail["can_arrive"])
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
            draft_revision="",
        )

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
        return result["therapy_session"]
