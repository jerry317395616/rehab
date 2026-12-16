"""Exercise practitioner lifecycle and selectors on a muted, rollback-only site."""

import unittest
from unittest.mock import patch
from uuid import uuid4

import frappe

from rehab import medical_staff as S, system_admin_bootstrap as B


class MedicalStaffTests(unittest.TestCase):
    def setUp(self):
        assert frappe.local.site.startswith("test_") and frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.set_user("Administrator")
        frappe.db.savepoint("medical_staff_test")
        self.addCleanup(self.rollback)
        self.commit = patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit"))
        self.commit.start()
        self.code = "MS-" + uuid4().hex[:9]
        self.company, self.other = frappe.get_all("Company", pluck="name", limit=2)
        self.dept = frappe.get_doc(dict(doctype="Medical Department", department=self.code)).insert().name
        self.admin_role = B.baseline()["role"]["role_name"]

    def rollback(self):
        self.commit.stop()
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="medical_staff_test")
        frappe.clear_cache()

    def user(self, suffix, *roles):
        return frappe.get_doc(dict(doctype="User", email=f"{self.code}-{suffix}@example.invalid".lower(),
            first_name=self.code, user_type="System User", send_welcome_email=0,
            roles=[dict(role=role) for role in roles] or [dict(role="Rehab Therapist")])).insert().name

    def create(self, **extra):
        return S.save(dict(values={"first_name":self.code, S.KIND:"Doctor", S.COMPANY:self.company,
                                  "department":self.dept, **extra}))

    def employee(self, company):
        gender = frappe.get_all("Gender", pluck="name", limit=1)[0]
        return frappe.get_doc(dict(doctype="Employee", first_name=self.code, company=company,
            employee_number=self.code, gender=gender, date_of_birth="1990-01-01",
            date_of_joining="2025-01-01", status="Active")).insert().name

    def test_single_role_create_bind_edit_and_stop(self):
        # The reusable test site predates the production role snapshot. Start
        # with the same source access granted to the role on the live site.
        baseline = B.baseline()
        missing = {dt:baseline["permissions"][dt] for dt in ("Company", "Medical Department", "User")
                   if not frappe.db.exists("Custom DocPerm", {"parent":dt, "role":self.admin_role})}
        if missing:
            B.seed_permissions({**baseline, "permissions":missing})
        user = self.user("doctor", "Rehab Physician")
        admin = self.user("admin", self.admin_role)
        employee = self.employee(self.company)
        frappe.set_user(admin)
        result = self.create(user_id=user, employee=employee)
        name = result["name"]
        data = S.detail(name)
        self.assertEqual(data["doc"]["employee_number"], self.code)
        self.assertFalse(frappe.has_permission("Employee", "read", doc=employee))
        self.assertFalse(frappe.has_permission("User Permission", "create"))
        self.assertTrue(frappe.db.exists("User Permission", {"user":user, "allow":S.TYPE, "for_value":name}))
        self.assertIn(employee, {row["value"] for row in S.options("employee", self.code, self.company)})
        self.assertIn(name, {row.name for row in S.listing(employee_number=self.code)["data"]})
        self.assertTrue(S.doctor_account(user, self.company))
        changed = S.save(dict(name=name, modified=result["modified"], values={S.POST:"临床医生"}))
        preview = S.preview_status(name)
        self.assertEqual(preview["modified"], changed["modified"])
        S.set_status(dict(name=name, modified=preview["modified"], status="Disabled", confirmed=True))
        self.assertFalse(S.doctor_account(user, self.company))
        self.assertTrue(frappe.db.get_value("User", user, "enabled"))
        self.assertEqual(frappe.db.get_value(S.TYPE, name, "user_id"), user)

    def test_binding_is_unique_and_old_binding_cannot_be_replaced(self):
        user = self.user("first")
        other = self.user("other")
        created = self.create(user_id=user)
        with self.assertRaisesRegex(frappe.ValidationError, "已关联"):
            self.create(user_id=user)
        with self.assertRaisesRegex(frappe.ValidationError, "身份纠错"):
            S.save(dict(name=created["name"], modified=created["modified"], values={"user_id":other}))

    def test_employee_cross_company_and_duplicate_denied(self):
        employee = self.employee(self.other)
        with self.assertRaisesRegex(frappe.ValidationError, "同一机构"):
            self.create(employee=employee)
        self.create(employee=employee, **{S.COMPANY:self.other})
        with self.assertRaisesRegex(frappe.ValidationError, "已关联"):
            self.create(employee=employee, **{S.COMPANY:self.other})

    def test_therapist_never_a_doctor_and_stopped_unavailable_to_roster(self):
        from rehab.staff_project_scope import can_use_account

        user = self.user("therapist", "Rehab Therapist", "Rehab Physician")
        created = self.create(user_id=user, **{S.KIND:"Therapist"})
        from rehab.patient_visit_console import references
        self.assertNotIn(created["name"], {row["value"] for row in references("practitioner", department=self.dept)})
        self.assertFalse(S.doctor_account(user, self.company))
        self.assertTrue(S.therapist_available(user, self.company))
        self.assertFalse(S.therapist_available(user, self.other))
        encounter = frappe.get_doc(dict(doctype="Patient Encounter", practitioner=created["name"], company=self.company))
        with self.assertRaisesRegex(frappe.ValidationError, "接诊条件"):
            S.guard_encounter(encounter)
        S.set_status(dict(**created, status="Disabled", confirmed=True))
        self.assertFalse(S.therapist_available(user, self.company))
        self.assertFalse(can_use_account(user, self.company))

    def test_status_after_account_disabled_and_version_check(self):
        user = self.user("disabled")
        created = self.create(user_id=user)
        frappe.db.set_value("User", user, "enabled", 0)
        with self.assertRaises(frappe.TimestampMismatchError):
            S.set_status(dict(name=created["name"], modified="stale", status="Disabled", confirmed=True))
        S.set_status(dict(**created, status="Disabled", confirmed=True))
        self.assertEqual(frappe.db.get_value(S.TYPE, created["name"], "status"), "Disabled")

    def test_scoped_admin_list_and_detail_respect_medical_department(self):
        visible = self.create()
        other = frappe.get_doc(dict(doctype="Medical Department", department=self.code+" other")).insert().name
        hidden = self.create(department=other)
        user = self.user("scoped", self.admin_role)
        for source, name in (("Company", self.company), ("Medical Department", self.dept)):
            frappe.get_doc(dict(doctype="User Permission", user=user, allow=source, for_value=name,
                                apply_to_all_doctypes=1)).insert()
        frappe.clear_cache()
        frappe.set_user(user)
        self.assertEqual({row.name for row in S.listing(keyword=self.code)["data"]}, {visible["name"]})
        with self.assertRaises(frappe.PermissionError):
            S.detail(hidden["name"])

    def test_api_and_native_cannot_change_unrelated_fields_under_new_grant(self):
        created = self.create()
        user = self.user("restricted", self.admin_role)
        frappe.set_user(user)
        with self.assertRaises(frappe.PermissionError):
            S.save(dict(**created, values={"show_in_portal":1}))
        doc = frappe.get_doc(S.TYPE, created["name"])
        doc.show_in_portal = 1
        with self.assertRaises(frappe.PermissionError):
            doc.save()

    def test_legacy_practitioners_and_unbound_therapists_keep_eligibility(self):
        user = self.user("legacy", "Rehab Physician")
        frappe.get_doc(dict(doctype=S.TYPE, first_name=self.code, department=self.dept, user_id=user)).insert()
        self.assertTrue(S.doctor_account(user, self.company))
        unbound = self.user("unbound", "Rehab Therapist")
        self.assertTrue(S.therapist_available(unbound, self.company))

    def test_employee_directory_links_and_lifecycle_feed_medical_staff(self):
        if not frappe.db.exists("DocType", "Rehab Employee Directory"):
            self.skipTest("Employee directory metadata is not installed")
        from rehab.console import console_employees as E

        baseline = B.baseline()
        sources = ("Company", "Department", "Gender", "Medical Department", "User")
        missing = {dt:baseline["permissions"][dt] for dt in sources
                   if not frappe.db.exists("Custom DocPerm", {"parent":dt, "role":self.admin_role})}
        if missing:
            B.seed_permissions({**baseline, "permissions":missing})
        actor = self.user("directory", self.admin_role)
        doctor = self.user("directory-doctor", "Rehab Physician")
        gender = frappe.get_all("Gender", pluck="name", limit=1)[0]
        frappe.set_user(actor)
        employee = E.save(dict(values=dict(first_name=self.code, company=self.company, gender=gender,
            employee_number=self.code, date_of_birth="1990-01-02", date_of_joining="2025-01-01")))
        self.assertIn(employee["name"], {row["value"] for row in S.options("employee", self.code, self.company)})
        person = self.create(user_id=doctor, employee=employee["name"])
        self.assertEqual(S.detail(person["name"])["doc"]["employee_number"], self.code)
        self.assertEqual(E.detail(employee["name"])["practitioners"][0]["name"], person["name"])
        E.set_status(dict(**employee, status="Suspended", confirmed=True))
        self.assertFalse(S.doctor_account(doctor, self.company))
        self.assertEqual(frappe.db.get_value(S.TYPE, person["name"], "employee"), employee["name"])
        self.assertTrue(frappe.db.get_value("User", doctor, "enabled"))

    def self_scoped_admin(self):
        if not frappe.db.exists("DocType", S.REGISTRATION):
            self.skipTest("Scoped registration metadata is not installed")
        baseline = B.baseline()
        missing = {dt:baseline["permissions"][dt] for dt in ("Company", "Medical Department", "User")
                   if not frappe.db.exists("Custom DocPerm", {"parent":dt, "role":self.admin_role})}
        if missing:
            B.seed_permissions({**baseline, "permissions":missing})
        actor = self.user("scoped-admin", self.admin_role)
        target = self.user("scoped-target", "Rehab Therapist")
        own = self.create(user_id=actor)["name"]
        self.assertTrue(frappe.db.exists("User Permission", {"user":actor, "allow":S.TYPE, "for_value":own}))
        frappe.clear_cache()
        return actor, target, own

    def test_scoped_admin_can_manage_other_staff_and_keeps_native_personal_scope(self):
        actor, target, own = self.self_scoped_admin()
        employee = self.employee(self.company)
        template = dict(first_name=self.code+" treatment", user_id=target, employee=employee, **{S.KIND:"Therapist"})
        frappe.set_user(actor)
        doc = frappe.get_doc(dict(doctype=S.TYPE, department=self.dept, **template, **{S.COMPANY:self.company}))
        self.assertFalse(frappe.has_permission(S.TYPE, "create", doc=doc))
        created = self.create(**template)
        name = created["name"]
        self.assertEqual(frappe.db.get_value(S.TYPE, name, "user_id"), target)
        self.assertEqual(frappe.db.get_value(S.TYPE, name, "employee"), employee)
        self.assertTrue(S.therapist_available(target, self.company))
        self.assertTrue(frappe.db.exists("User Permission", {"user":target, "allow":S.TYPE, "for_value":name}))
        self.assertTrue(frappe.db.exists("User Permission", {"user":actor, "allow":S.TYPE, "for_value":own}))
        self.assertFalse(frappe.has_permission(S.TYPE, "read", doc=name))
        listed = {row.name: row.can_edit for row in S.listing(keyword=self.code)["data"]}
        self.assertTrue(listed[name])
        detail = S.detail(name)
        self.assertEqual(detail["doc"]["name"], name)
        self.assertTrue(detail["can_edit"])
        self.assertIsInstance(S.relationships(name), dict)
        self.assertNotIn(name, frappe.get_list(S.TYPE, pluck="name"))
        self.assertFalse(frappe.has_permission(S.TYPE, "write", doc=name))
        self.assertFalse(frappe.has_permission(S.TYPE, "delete", doc=name))
        with self.assertRaises(frappe.PermissionError):
            S.save(dict(**created, values={"show_in_portal": 1}))
        with self.assertRaises(frappe.ValidationError):
            S.save(dict(**created, values={"user_id": ""}))
        updated = S.save(dict(**created, values={S.POST: "治疗师"}))
        self.assertEqual(frappe.db.get_value(S.TYPE, name, S.POST), "治疗师")
        self.assertEqual(S.preview_status(name)["modified"], updated["modified"])
        stopped = S.set_status(dict(**updated, status="Disabled", confirmed=True))
        self.assertFalse(S.therapist_available(target, self.company))
        S.set_status(dict(**stopped, status="Active", confirmed=True))
        self.assertTrue(S.therapist_available(target, self.company))

    def test_native_write_alone_does_not_bypass_personal_scope(self):
        actor, _, _ = self.self_scoped_admin()
        created = self.create()
        frappe.db.set_value("Custom DocPerm", {"role": self.admin_role, "parent": S.REGISTRATION}, "write", 0)
        frappe.clear_cache()
        frappe.set_user(actor)
        self.assertFalse(S.detail(created["name"])["can_edit"])
        with self.assertRaises(frappe.PermissionError):
            S.save(dict(**created, values={"first_name":"other"}))
        with self.assertRaises(frappe.PermissionError):
            S.set_status(dict(**created, status="Disabled", confirmed=True))

    def test_native_create_alone_does_not_bypass_personal_scope(self):
        actor, target, _ = self.self_scoped_admin()
        filters = {"role":self.admin_role, "parent":S.REGISTRATION, "permlevel":0}
        frappe.db.set_value("Custom DocPerm", filters, "create", 0)
        frappe.clear_cache()
        frappe.set_user(actor)
        with self.assertRaises(frappe.PermissionError):
            self.create(user_id=target)

    def test_scoped_registration_respects_company_and_medical_department_access(self):
        actor, target, _ = self.self_scoped_admin()
        other_dept = frappe.get_doc(
            dict(doctype="Medical Department", department=self.code+" other")).insert().name
        for dt, value in (("Company", self.company), ("Medical Department", self.dept)):
            frappe.get_doc(dict(doctype="User Permission", user=actor, allow=dt, for_value=value,
                                apply_to_all_doctypes=1)).insert()
        frappe.clear_cache()
        frappe.set_user(actor)
        with self.assertRaises(frappe.PermissionError):
            self.create(user_id=target, **{S.COMPANY:self.other})
        with self.assertRaises(frappe.PermissionError):
            self.create(user_id=target, department=other_dept)
        self.assertTrue(self.create(user_id=target)["name"])

    def test_unrelated_practitioner_user_permission_is_preserved(self):
        actor, target, _ = self.self_scoped_admin()
        other = self.create()["name"]
        frappe.get_doc(dict(doctype="User Permission", user=actor, allow=S.TYPE, for_value=other,
                            apply_to_all_doctypes=1)).insert()
        frappe.clear_cache()
        frappe.set_user(actor)
        with self.assertRaises(frappe.PermissionError):
            self.create(user_id=target)

    def test_delegated_directory_keeps_company_and_department_limits(self):
        actor, _, own = self.self_scoped_admin()
        dept_b = frappe.get_doc(dict(doctype="Medical Department", department=self.code+" scope B")).insert().name
        allowed = self.create(first_name=self.code+" allowed")["name"]
        denied_company = self.create(first_name=self.code+" company B", **{S.COMPANY:self.other})["name"]
        denied_department = self.create(first_name=self.code+" department B", department=dept_b)["name"]
        legacy = frappe.get_doc(dict(doctype=S.TYPE, first_name=self.code+" native", department=self.dept)).insert().name
        for dt, value in (("Company", self.company), ("Medical Department", self.dept)):
            frappe.get_doc(dict(doctype="User Permission", user=actor, allow=dt, for_value=value,
                                apply_to_all_doctypes=1)).insert()
        frappe.clear_cache()
        frappe.set_user(actor)
        listing = S.listing(keyword=self.code, page_size=1)
        self.assertEqual(listing["total"], 2)
        self.assertEqual(len(listing["data"]), 1)
        first, second = (S.listing(keyword=self.code, page_size=1, current=i)["data"][0].name for i in (1, 2))
        self.assertEqual({first, second}, {own, allowed})
        for name in (denied_company, denied_department, legacy):
            with self.assertRaises(frappe.PermissionError):
                S.detail(name)
            with self.assertRaises(frappe.PermissionError):
                S.preview_status(name)

    def test_delegated_directory_reads_legacy_record_without_company_scope(self):
        actor, _, own = self.self_scoped_admin()
        legacy = frappe.get_doc(dict(doctype=S.TYPE, first_name=self.code+" native", department=self.dept)).insert().name
        frappe.set_user(actor)
        self.assertEqual({row.name for row in S.listing(keyword=self.code)["data"]}, {own, legacy})
        self.assertEqual(S.detail(legacy)["doc"]["name"], legacy)
        self.assertNotIn(legacy, frappe.get_list(S.TYPE, pluck="name"))

    def test_directory_expansion_respects_read_grant_revocation(self):
        actor, _, own = self.self_scoped_admin()
        other = self.create(first_name=self.code+" other")["name"]
        frappe.db.set_value("Custom DocPerm", {"role":self.admin_role, "parent":S.REGISTRATION}, "read", 0)
        frappe.clear_cache()
        frappe.set_user(actor)
        self.assertEqual({row.name for row in S.listing(keyword=self.code)["data"]}, {own})
        with self.assertRaises(frappe.PermissionError):
            S.detail(other)
