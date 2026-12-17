"""Rollback-only acceptance tests against a muted, isolated Frappe site."""

import unittest
from unittest.mock import patch
from uuid import uuid4

import frappe

from rehab import medical_staff as staff
from rehab import personnel_onboarding as onboarding
from rehab import (
    personnel_center as C,
    personnel_changes as moves,
    department_directory as departments,
)


class PersonnelCenterTests(unittest.TestCase):
    def setUp(self):
        assert (
            frappe.local.site.startswith("test_")
            and frappe.conf.mute_emails
            and frappe.conf.pause_scheduler
        )
        frappe.set_user("Administrator")
        frappe.db.savepoint("personnel_onboarding_test")
        self.addCleanup(self.undo)
        self.commit = patch.object(
            frappe.db, "commit", side_effect=AssertionError("Unexpected commit")
        )
        self.commit.start()
        self.label = "Staff-" + uuid4().hex[:12]
        self.email = self.label.lower() + "@example.invalid"
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
        gender = frappe.get_all("Gender", pluck="name", limit=1)[0]
        choices = staff.options("department", company=self.company)
        self.dept = next((r["value"] for r in choices if not r.get("disabled")), None)
        if not self.dept:
            self.dept = (
                frappe.get_doc(dict(doctype="Medical Department", department=self.label))
                .insert()
                .name
            )
        self.employee = dict(
            first_name=self.label,
            company=self.company,
            employee_number=self.label,
            gender=gender,
            date_of_birth="1991-01-01",
            date_of_joining="2020-01-01",
        )
        self.clinical = dict(
            first_name=self.label,
            rehab_staff_kind="Therapist",
            rehab_staff_company=self.company,
            department=self.dept,
        )
        self.account = dict(
            email=self.email,
            first_name=self.label,
            enabled=True,
            roles=["Rehab Therapist"],
            credential_mode="password",
        )
        self.account["password"] = self.account["password_confirm"] = "Ab1!" + uuid4().hex

    def undo(self):
        self.commit.stop()
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="personnel_onboarding_test")

    def request(self, **parts):
        return {"request_id": str(uuid4()), **parts}

    def create(self, all_files=True):
        data = self.request(employee=self.employee)
        if all_files:
            data.update(
                account=self.account,
                practitioner=self.clinical,
                profile=dict(phone="020-12345678"),
                credential=dict(name="执业证", number="X-1", until=frappe.utils.today()),
            )
        saved = onboarding.save(data)
        self.assertEqual(saved, onboarding.save(data))
        row = next(
            r for r in C.listing(keyword=self.label)["data"] if r.employee == saved["employee"]
        )
        return row

    def act(self, row, action, values):
        draft = dict(
            key=row.key,
            version=C.detail(row.key)["version"],
            action=action,
            reason="隔离验收",
            values=values,
        )
        review = moves.preview(draft)
        self.assertFalse(review["blocked"], review)
        moves.confirm(dict(draft, token=review["token"]))

    def test_clinical(self):
        r = self.create()
        self.assertIn("Rehab Therapist", r.jobs)
        view = C.detail(r.key)
        self.assertEqual(view["profile"]["phone"], "020-12345678")
        self.assertEqual(view["credentials"][0]["number"], "X-1")
        self.assertIn("资质将在 30 天内到期", r.notes)
        self.act(
            r, "credential", dict(entries=[dict(name="职业证书", number="T-2", until="2020-01-01")])
        )
        self.assertIn("资质已到期", C.detail(r.key)["row"].issues)
        self.assertTrue(r.employee_number)
        self.assertGreaterEqual(len(C.history(r.key)["data"]), 2)
        self.assertNotIn("T-2", str(C.history(r.key)))
        self.act(r, "suspend", {})
        self.assertEqual(frappe.db.get_value("Employee", r.employee, "status"), "Suspended")
        self.assertFalse(frappe.db.get_value("User", r.user, "enabled"))
        self.assertEqual(frappe.db.get_value(staff.TYPE, r.practitioner, "status"), "Disabled")
        self.assertNotIn("Rehab Therapist", frappe.get_roles(r.user))

    def test_move_and_status(self):
        r = self.create(False)
        target = departments.create(
            dict(
                values=dict(
                    company=self.company,
                    department_name="QAD" + uuid4().hex[:6],
                    is_group=0,
                    disabled=0,
                )
            )
        )["name"]
        self.act(r, "move", dict(department=target))
        self.assertEqual(C.detail(r.key)["row"].department, target)
        for action, status in (("suspend", "Suspended"), ("resume", "Active"), ("leave", "Left")):
            self.act(r, action, dict(date=frappe.utils.today()) if action == "leave" else {})
            self.assertEqual(frappe.db.get_value("Employee", r.employee, "status"), status)
        self.assertTrue(any(x["action_label"] == "离职" for x in C.history(r.key)["data"]))

    def test_version_and_authority(self):
        r = self.create(False)
        data = dict(
            key=r.key,
            version=C.detail(r.key)["version"],
            action="profile",
            reason="隔离验收",
            values={"title": "技术员"},
        )
        token = moves.preview(data)["token"]
        with self.assertRaises(frappe.TimestampMismatchError):
            moves.confirm(dict(data, token=token, values={"title": "主管"}))
        moves.confirm(dict(data, token=token))
        with self.assertRaises(frappe.TimestampMismatchError):
            moves.confirm(dict(data, token=token))
        with self.assertRaises(frappe.PermissionError):
            C.detail("employee:missing")
        frappe.set_user("Guest")
        with self.assertRaises((frappe.AuthenticationError, frappe.PermissionError)):
            C.detail(r.key)

    def test_blocked_and_handover(self):
        r = self.create(False)
        next_user = onboarding.save(
            self.request(
                employee=dict(
                    self.employee, first_name=self.label + "B", employee_number=uuid4().hex[:7]
                )
            )
        )
        self.act(r, "handover", dict(recipient=next_user["employee"], note="核对后办理交接"))
        self.assertIn(next_user["employee"], C.history(r.key)["data"][0].summary)
        with patch.object(moves, "dependencies", return_value=["仍有预约"]):
            data = dict(
                key=r.key,
                version=C.detail(r.key)["version"],
                action="suspend",
                reason="隔离验收",
                values={},
            )
            self.assertFalse(moves.preview(data)["token"])
            with self.assertRaises(frappe.TimestampMismatchError):
                moves.confirm(dict(data, token="invalid"))
        self.assertEqual(frappe.db.get_value("Employee", r.employee, "status"), "Active")

    def test_batch(self):
        from rehab import personnel_import as batch

        target = departments.create(
            dict(
                values=dict(
                    company=self.company,
                    department_name="QAD" + uuid4().hex[:6],
                    is_group=0,
                    disabled=0,
                )
            )
        )["name"]
        row = dict(self.employee, department=target)
        del row["company"], row["employee_number"]
        data = dict(company=self.company, rows=[row, dict(row, first_name=self.label + "B")])
        self.assertFalse(batch.preview(dict(data, rows=[row, row]))["token"])
        review = batch.preview(data)
        self.assertTrue(review["token"], review)
        with self.assertRaises(frappe.TimestampMismatchError):
            batch.confirm(dict(data, rows=[row], token=review["token"]))
        save = onboarding.save
        with patch.object(
            onboarding,
            "save",
            side_effect=lambda x: (
                save(x) if x["employee"]["first_name"] == self.label else frappe.throw("rollback")
            ),
        ):
            with self.assertRaises(frappe.ValidationError):
                batch.confirm(dict(data, token=review["token"]))
        self.assertFalse(frappe.db.exists("Employee", {"first_name": self.label}))
        self.assertEqual(batch.confirm(dict(data, token=review["token"]))["count"], 2)
        staff_rows = C.listing(keyword=self.label)["data"]
        self.assertEqual(len(staff_rows), 2)
        self.assertTrue(all(r.employee_number.startswith("YG-") and not r.user for r in staff_rows))
        self.assertFalse(batch.preview(data)["token"])

    def test_shared(self):
        row = self.create()
        s = C.state(row)
        s.employee.user_id = row.user
        s.user.append("roles", dict(role="Employee"))
        plan, blocks = moves.account_plan(row, s, "leave", False)
        self.assertFalse(plan["disable"])
        self.assertTrue(blocks)
        s.employee.user_id = None
        plan, blocks = moves.account_plan(row, s, "suspend", False)
        self.assertFalse(plan["disable"])
        self.assertNotIn("Employee", plan["remove"])

    def test_resume_does_not_enable_login(self):
        data = self.request(employee=self.employee, account=self.account)
        ids = onboarding.save(data)
        r = next(x for x in C.listing(keyword=self.label)["data"] if x.employee == ids["employee"])
        self.assertEqual(frappe.db.get_value("Employee", r.employee, "user_id"), r.user)
        self.act(r, "suspend", {})
        self.assertFalse(frappe.db.get_value("User", r.user, "enabled"))
        self.act(r, "resume", {})
        self.assertEqual(frappe.db.get_value("Employee", r.employee, "status"), "Active")
        self.assertFalse(frappe.db.get_value("User", r.user, "enabled"))
