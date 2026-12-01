"""Rollback-only acceptance tests against a muted, isolated Frappe site."""
import unittest
from unittest.mock import patch
from uuid import uuid4

import frappe

from rehab import medical_staff as staff
from rehab import personnel_onboarding as onboarding
from rehab import personnel_jobs as jobs
from rehab.role_catalog import JOBS
from rehab import system_admin_bootstrap as bootstrap


class PersonnelOnboardingTests(unittest.TestCase):
    def setUp(self):
        assert frappe.local.site.startswith("test_") and frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.set_user("Administrator")
        frappe.db.savepoint("personnel_onboarding_test")
        self.addCleanup(self.undo)
        self.commit = patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit"))
        self.commit.start()
        self.label = "Staff-" + uuid4().hex[:12]
        self.email = self.label.lower() + "@example.invalid"
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
        gender = frappe.get_all("Gender", pluck="name", limit=1)[0]
        choices = staff.options("department", company=self.company)
        self.dept = next((r["value"] for r in choices if not r.get("disabled")), None)
        if not self.dept:
            self.dept = frappe.get_doc(dict(doctype="Medical Department", department=self.label)).insert().name
        self.employee = dict(first_name=self.label, company=self.company, employee_number=self.label,
                             gender=gender, date_of_birth="1991-01-01", date_of_joining="2020-01-01")
        self.clinical = dict(first_name=self.label, rehab_staff_kind="Therapist",
                             rehab_staff_company=self.company, department=self.dept)
        self.account = dict(email=self.email, first_name=self.label, enabled=True, roles=["Rehab Therapist"],
                            credential_mode="password")
        self.account["password"] = self.account["password_confirm"] = "Ab1!" + uuid4().hex

    def undo(self):
        self.commit.stop()
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="personnel_onboarding_test")

    def request(self, **parts):
        return {"request_id": str(uuid4()), **parts}

    def test_clinical_links_and_retry(self):
        payload = self.request(account=self.account, employee=self.employee, practitioner=self.clinical)
        first = onboarding.save(payload)
        self.assertEqual(first, onboarding.save(payload))
        self.assertEqual(first["user"], self.email)
        self.assertFalse(frappe.db.get_value("Employee", first["employee"], "user_id"))
        self.assertEqual(frappe.db.get_value(staff.TYPE, first["practitioner"], ["user_id", "employee"]),
                         (first["user"], first["employee"]))
        self.assertTrue(staff.therapist_available(self.email, self.company))
        from rehab.personnel_directory import list_people
        for view in ("all", "user", "employee", "practitioner"):
            listing = list_people(view=view, keyword=self.label)
            self.assertEqual(listing["total"], 1)
            self.assertEqual({key: listing["data"][0][key] for key in first}, first)
        with self.assertRaisesRegex(frappe.ValidationError, "办理资料已变化"):
            onboarding.save({**payload, "link_employee_account": True})
        for field in ("password", "password_confirm"):
            payload["account"][field] = "a different secret"
        self.assertEqual(onboarding.save(payload), first)

    def test_explicit_hr_self_service_and_nonclinical_account(self):
        ids = onboarding.save(self.request(account=self.account, employee=self.employee))
        self.assertEqual(frappe.db.get_value("Employee", ids["employee"], "user_id"), ids["user"])
        ids = onboarding.save(self.request(existing={"user": ids["user"], "employee": ids["employee"]},
                                           practitioner=self.clinical, link_employee_account=True))
        self.assertEqual(frappe.db.get_value(staff.TYPE, ids["practitioner"], "employee"), ids["employee"])

    def test_username_survives_onboarding_and_duplicate_is_rejected(self):
        from rehab.personnel_directory import list_people
        username = "staffalias" + uuid4().hex[:12]
        account = {**self.account, "username": username}
        user = onboarding.save(self.request(account=account))["user"]
        rows = list_people(view="user", keyword=username)["data"]
        self.assertEqual([(row["user"], row["username"]) for row in rows], [(user, username)])
        duplicate = {**account, "email": "second-" + self.email}
        with self.assertRaisesRegex(frappe.ValidationError, "用户名已存在"):
            onboarding.save(self.request(account=duplicate))
        self.assertFalse(frappe.db.exists("User", duplicate["email"]))

    def test_add_hr_link_to_existing_triad(self):
        ids = onboarding.save(self.request(account=self.account, employee=self.employee, practitioner=self.clinical))
        self.assertEqual(ids, onboarding.save(self.request(existing=ids, link_employee_account=True)))
        self.assertEqual(frappe.db.get_value("Employee", ids["employee"], "user_id"), ids["user"])

    def test_existing_employee_and_external_practitioner_can_be_linked(self):
        employee = onboarding.save(self.request(employee=self.employee))["employee"]
        practitioner = onboarding.save(self.request(practitioner=self.clinical))["practitioner"]
        result = onboarding.save(self.request(existing={"employee": employee, "practitioner": practitioner}))
        self.assertEqual(result, {"user": None, "employee": employee, "practitioner": practitioner})
        self.assertEqual(frappe.db.get_value(staff.TYPE, practitioner, "employee"), employee)

    def test_failed_clinical_write_rolls_back_account_employee_and_receipt(self):
        payload = self.request(account=self.account, employee=self.employee,
                               practitioner={**self.clinical, "department": "missing-" + self.label})
        with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
            onboarding.save(payload)
        self.assertFalse(frappe.db.exists("User", self.email))
        self.assertFalse(frappe.db.exists("Employee", {"employee_number": self.label}))
        self.assertFalse(frappe.db.exists(onboarding.RECEIPT, {"account": self.email}))

    def test_invitation_callback_and_queue_follow_composite_transaction(self):
        from frappe.email.doctype.email_queue.email_queue import EmailQueue, QueueBuilder

        account = {k: v for k, v in self.account.items() if k not in ("password", "password_confirm")}
        account["credential_mode"] = "invitation"
        payload = self.request(account=account, employee=self.employee, practitioner=self.clinical)
        mail_ids = []

        def local_queue(builder, send_now=False):
            self.assertFalse(send_now)
            doc = EmailQueue.new({"recipients": [self.email], "sender": "sender@example.invalid", "unsubscribe_params": None,
                                  "message": "isolated invitation", "status": "Not Sent"}, ignore_permissions=True)
            mail_ids.append(doc.name)
            return doc

        # Exercise the actual User welcome hook and frappe.sendmail callbacks
        # with a database queue, without a configured mail account or network.
        with patch.object(onboarding.users, "invitation_available", return_value=True), \
             patch.object(QueueBuilder, "process", local_queue), patch.object(EmailQueue, "send") as send:
            prior = len(frappe.db.after_commit)
            try:
                failed = {**payload, "practitioner": {**self.clinical, "department": "missing-" + self.label}}
                with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
                    onboarding.save(failed)
                self.assertEqual(len(mail_ids), 1)
                self.assertFalse(frappe.db.exists("Email Queue", mail_ids[0]))
                self.assertEqual(len(frappe.db.after_commit), prior)
                result = onboarding.save(payload)
                self.assertTrue(frappe.db.exists("Email Queue", mail_ids[1]))
                self.assertEqual(onboarding.save(payload), result)
                self.assertEqual(len(mail_ids), 2)
                self.assertEqual(frappe.db.after_commit.cut(prior).count(send), 1)
                send.assert_not_called()
            finally:
                frappe.db.after_commit.truncate(prior)

    def test_cannot_join_different_people_or_replace_existing_identity(self):
        with self.assertRaisesRegex(frappe.ValidationError, "姓名不一致"):
            onboarding.save(self.request(account={**self.account, "first_name": self.label + "-B"},
                                         employee=self.employee))
        ids = onboarding.save(self.request(account=self.account, employee=self.employee, practitioner=self.clinical))
        fresh = {**self.account, "email": "new-" + self.email}
        with self.assertRaisesRegex(frappe.ValidationError, "已有关联|已与其他人员"):
            onboarding.save(self.request(existing={"employee": ids["employee"], "practitioner": ids["practitioner"]},
                                         account=fresh))
        self.assertFalse(frappe.db.exists("User", fresh["email"]))

    def test_no_implicit_workstation_access(self):
        with self.assertRaisesRegex(frappe.ValidationError, "桌面角色"):
            onboarding.save(self.request(account={**self.account, "roles": []}, practitioner=self.clinical))
        self.assertFalse(frappe.db.exists("User", self.email))
        user = onboarding.save(self.request(account={**self.account, "roles": []}))["user"]
        self.assertEqual(frappe.db.get_value("User", user, "user_type"), "Website User")
        from rehab.personnel_directory import list_people
        hits = list_people(view="user", keyword=self.email)
        self.assertEqual(hits["total"], 1)
        self.assertEqual((hits["data"][0]["user"], hits["data"][0]["user_type"]), (user, "Website User"))

    def test_job_scope_for_creation_and_edits(self):
        manager = "康复系统管理员"
        if not frappe.db.exists("Custom DocPerm", {"parent": "User", "role": manager}):
            defaults = bootstrap.baseline()
            bootstrap.seed_permissions({**defaults, "permissions": {"User": defaults["permissions"]["User"]}})
        self.assertEqual({r["name"] for r in jobs.creation_options()["roles"]}, set(JOBS))
        operator = onboarding.save(self.request(account={**self.account, "roles": [manager]}))["user"]
        target = frappe.get_doc(dict(doctype="User", email="target-" + self.email, first_name=self.label,
                                     send_welcome_email=0, roles=[dict(role=k) for k in
                                     (manager, "Accounts User", "Rehab Therapist")])).insert().name
        frappe.set_user(operator)
        expected = set(JOBS) - {manager}
        self.assertEqual({r["name"] for r in jobs.creation_options()["roles"]}, expected)
        candidate = "new-" + self.email
        for forbidden in (manager, "Accounts User", "System Manager", "Rehab Refund Reviewer"):
            with self.assertRaises(frappe.ValidationError):
                onboarding.save(self.request(account={**self.account, "email": candidate, "roles": [forbidden]}))
            self.assertFalse(frappe.db.exists("User", candidate))
        onboarding.save(self.request(account={**self.account, "email": candidate,
                                               "roles": ["Rehab Physician", "Rehab Therapist"]}))
        state = jobs.get_jobs(target)
        self.assertEqual(set(state["selected"]), {"Rehab Therapist"})
        self.assertEqual(state["fixed_jobs"], [manager])
        self.assertFalse(state["requires_desk"])
        payload = dict(user=target, modified=state["modified"], roles=["Rehab Physician"])
        for forbidden in (manager, "Accounts User"):
            with self.assertRaises(frappe.ValidationError):
                jobs.save_jobs({**payload, "roles": [forbidden]})
        jobs.save_jobs(payload)
        actual = {r.role for r in frappe.get_doc("User", target).roles}
        self.assertEqual(actual & (set(JOBS) | {"Accounts User"}), {manager, "Accounts User", "Rehab Physician"})
        with self.assertRaises(frappe.TimestampMismatchError):
            jobs.save_jobs({**payload, "roles": []})
        frappe.set_user("Administrator")
        site_manager = frappe.get_doc(dict(doctype="User", email="site-" + self.email, first_name=self.label,
                                           send_welcome_email=0, roles=[dict(role="System Manager")])).insert()
        frappe.set_user(site_manager.name)
        self.assertEqual({r["name"] for r in jobs.creation_options()["roles"]}, set(JOBS))
        state = jobs.get_jobs(candidate)
        jobs.save_jobs(dict(user=candidate, modified=state["modified"], roles=[manager]))
        self.assertIn(manager, frappe.get_roles(candidate))

    def test_pending_account_profiles_and_desk_confirmation(self):
        pending = onboarding.save(self.request(account={**self.account, "roles": []}))["user"]
        state = jobs.get_jobs(pending)
        jobs.save_jobs(dict(user=pending, modified=state["modified"], roles=["Rehab Therapist"]))
        state = jobs.get_jobs(pending)
        self.assertTrue(state["requires_desk"])
        empty = dict(user=pending, modified=state["modified"], roles=[])
        with self.assertRaisesRegex(frappe.ValidationError, "工作台"):
            jobs.save_jobs(empty)
        jobs.save_jobs({**empty, "confirm_loss_of_desk_access": True})
        self.assertEqual(frappe.db.get_value("User", pending, "user_type"), "Website User")
        profile = frappe.get_doc(dict(doctype="Role Profile", role_profile=self.label,
                                      roles=[dict(role="Rehab Therapist"), dict(role="Accounts User")]))
        # This new test-only profile has no existing members to update in a background job.
        with patch.object(profile, "queue_action"):
            profile.insert()
        target = frappe.get_doc("User", pending)
        target.append("role_profiles", {"role_profile": profile.name})
        target.save()
        state = jobs.get_jobs(pending)
        self.assertTrue(state["profile_managed"])
        self.assertFalse(state["can_edit"])
        with self.assertRaises(frappe.PermissionError):
            jobs.save_jobs(dict(user=pending, modified=state["modified"], roles=[]))
        for account in ("Guest", "Administrator"):
            with self.assertRaises(frappe.PermissionError):
                jobs.get_jobs(account)
        portal = frappe.get_doc(dict(doctype="User", email="patient-" + self.email,
                                     first_name=self.label, send_welcome_email=0, roles=[dict(role="Patient")])).insert()
        with self.assertRaises(frappe.PermissionError):
            jobs.get_jobs(portal.name)

    def test_unauthorized_clinician_cannot_create_accounts(self):
        user = onboarding.save(self.request(account=self.account))["user"]
        frappe.set_user(user)
        with self.assertRaises(frappe.PermissionError):
            onboarding.save(self.request(account={**self.account, "email": "other-" + self.email}))

    def test_rehab_administrator_default_does_not_grant_hr_self_service(self):
        # Older test-site snapshots predate the standard role grants. Use the
        # application's shipped matrix, including its directory-only HR grant.
        defaults = bootstrap.baseline()
        role = defaults["role"]["role_name"]
        permissions = {dt: defaults["permissions"][dt] for dt in (
            "User", "Company", "Department", "Employee", "Gender", "Medical Department", staff.TYPE
        )}
        for dt in (onboarding.employees.ACCESS, staff.REGISTRATION):
            permissions[dt] = [{k: int(k in ("read", "write", "create")) for k in bootstrap.RULE_FIELDS}]
        missing = {dt: rows for dt, rows in permissions.items() if not frappe.db.exists(
            "Custom DocPerm", {"parent": dt, "role": role})}
        if missing:
            bootstrap.seed_permissions({**defaults, "permissions": missing})
        operator = onboarding.save(self.request(account={
            **self.account, "email": "manager-" + self.email, "roles": [role]
        }))["user"]
        frappe.set_user(operator)
        ids = onboarding.save(self.request(account=self.account, employee=self.employee, practitioner=self.clinical))
        self.assertFalse(frappe.db.get_value("Employee", ids["employee"], "user_id"))
        self.assertEqual(frappe.db.get_value(staff.TYPE, ids["practitioner"], "user_id"), ids["user"])
        with self.assertRaises(frappe.PermissionError):
            onboarding.save(self.request(existing=ids, link_employee_account=True))
        self.assertFalse(frappe.db.get_value("Employee", ids["employee"], "user_id"))
