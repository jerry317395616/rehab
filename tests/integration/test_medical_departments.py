"""Rollback-only tests against native Frappe controllers and permission queries."""
import unittest
from unittest.mock import patch
from uuid import uuid4

import frappe

from rehab import medical_departments as C, department_mapping as M


class MedicalDepartmentTests(unittest.TestCase):
    def setUp(self):
        assert frappe.local.site.startswith("test_")
        assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.set_user("Administrator")
        frappe.db.savepoint("medical_department_test")
        self.commit = patch.object(frappe.db, "commit", side_effect=AssertionError("Unexpected commit"))
        self.commit.start()
        self.code = "MD-" + uuid4().hex[:10]
        self.doc = frappe.get_doc(dict(doctype=C.TYPE, department=self.code)).insert()
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]

    def tearDown(self):
        self.commit.stop()
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="medical_department_test")
        frappe.clear_cache()

    def reader(self, write=True, state=False, create=False, scope=False):
        role = self.code + " role"
        frappe.get_doc(dict(doctype="Role", role_name=role, desk_access=1)).insert()
        from frappe.permissions import add_permission
        add_permission(C.TYPE, role, 0, "read")
        frappe.db.set_value("Custom DocPerm", {"parent": C.TYPE, "role": role, "permlevel": 0},
                            {"write": int(write), "create": int(create)})
        if state:
            add_permission(C.TYPE, role, 1, "read")
            frappe.db.set_value("Custom DocPerm", {"parent": C.TYPE, "role": role, "permlevel": 1}, "write", 1)
        user = frappe.get_doc(dict(doctype="User", email=self.code.lower()+"@example.invalid",
            first_name="测试", user_type="System User", send_welcome_email=0,
            roles=[dict(role=role)])).insert()
        if scope:
            frappe.get_doc(dict(doctype="User Permission", user=user.name, allow=C.TYPE,
                for_value=self.doc.name, apply_to_all_doctypes=1)).insert()
        frappe.clear_cache()
        frappe.set_user(user.name)
        return user

    def state(self, disabled=1):
        data = C.preview_action(self.doc.name, "state")
        C.run_action(dict(name=data["name"], modified=data["modified"], action="state",
                         disabled=disabled, confirmed=True))
        self.doc.reload()

    def organization(self):
        from frappe.utils.nestedset import get_root_of
        return frappe.get_doc(dict(doctype="Department", department_name=self.code,
            company=self.company, parent_department=get_root_of("Department"))).insert()

    def test_crud_preserves_portal_fields_and_native_audit(self):
        self.doc.show_in_portal = 1
        self.doc.save()
        C.save_entry(dict(name=self.doc.name, modified=str(self.doc.modified), values={"patient_care_type": ""}))
        self.doc.reload()
        self.assertEqual(self.doc.show_in_portal, 1)
        self.assertTrue(frappe.db.exists("Comment", {"reference_doctype": C.TYPE, "reference_name": self.doc.name}))
        created = C.save_entry(dict(values={"department": self.code + " NEW"}))
        details = C.get_entry(created["name"])
        C.run_action(dict(name=created["name"], modified=str(details["doc"]["modified"]), action="delete", confirmed=True))
        self.assertFalse(frappe.db.exists(C.TYPE, created["name"]))

    def test_rename_unused_native_and_api(self):
        old = self.doc.name
        result = C.run_action(dict(name=old, modified=str(self.doc.modified), action="rename",
                                  new_name=old+" R", confirmed=True))
        renamed = frappe.get_doc(C.TYPE, result["name"])
        self.assertEqual(renamed.department, old+" R")
        self.assertFalse(frappe.db.exists(C.TYPE, old))

    def test_referenced_rename_and_delete_blocked_across_native_paths(self):
        org = self.organization()
        M.save_mapping(dict(department=org.name, medical_department=self.doc.name, disabled=0))
        for op in ("rename", "delete"):
            with self.assertRaisesRegex(frappe.ValidationError, "已被引用"):
                C.preview_action(self.doc.name, op)
        with self.assertRaisesRegex(frappe.ValidationError, "已被引用"):
            frappe.rename_doc(C.TYPE, self.doc.name, self.doc.name+" R")
        with self.assertRaisesRegex(frappe.ValidationError, "已被引用"):
            frappe.delete_doc(C.TYPE, self.doc.name)

    def test_state_disallows_new_choices_preserves_mapping_history(self):
        org = self.organization()
        mapping = M.save_mapping(dict(department=org.name, medical_department=self.doc.name, disabled=0))
        self.state()
        self.assertNotIn(self.doc.name, {r["value"] for r in M.medical_options(self.company)})
        current = M.medical_options(self.company, current=self.doc.name)
        self.assertTrue(next(r for r in current if r["value"] == self.doc.name)["disabled"])
        self.assertEqual(frappe.db.get_value(M.TYPE, mapping["name"], "disabled"), 0)
        row = M.get_mappings(medical_department=self.doc.name)["data"][0]
        self.assertFalse(row["can_enable"])
        with self.assertRaisesRegex(frappe.ValidationError, "全局停用"):
            M.assert_scope(self.company, self.doc.name)
        self.state(0)
        self.assertIn(self.doc.name, {r["value"] for r in M.medical_options(self.company)})

    def test_global_state_does_not_enable_disabled_mapping(self):
        org = self.organization()
        M.save_mapping(dict(department=org.name, medical_department=self.doc.name, disabled=1))
        self.state(); self.state(0)
        self.assertEqual(M.medical_options(self.company), [])

    def test_state_requires_separate_permlevel_api_and_native(self):
        self.reader()
        self.assertFalse(C.get_entry(self.doc.name)["can_state"])
        with self.assertRaises(frappe.PermissionError):
            C.preview_action(self.doc.name, "state")
        with self.assertRaises(frappe.PermissionError):
            C.run_action(dict(name=self.doc.name, modified=str(self.doc.modified),
                             action="state", disabled=1, confirmed=True))
        # Direct native save must either reject or discard a non-writable field.
        self.doc.rehab_disabled = 1
        try:
            self.doc.save()
        except frappe.PermissionError:
            pass
        self.assertEqual(frappe.db.get_value(C.TYPE, self.doc.name, C.STATE), 0)

    def test_authorized_state_field_and_readonly_denial(self):
        self.reader(state=True)
        self.assertTrue(C.get_entry(self.doc.name)["can_state"])
        self.state()
        self.assertFalse(C.enabled(self.doc.name))

    def test_low_level_reader_choices_hide_disabled_without_exposing_state(self):
        self.state()
        self.reader(write=False)
        self.assertNotIn(C.STATE, C.get_entry(self.doc.name)["read_fields"])
        self.assertNotIn(self.doc.name, {r["value"] for r in M.medical_options()})
        current = M.medical_options(current=self.doc.name)
        self.assertTrue(next(r for r in current if r["value"] == self.doc.name)["disabled"])

    def test_create_role_can_create_without_global_state_grant(self):
        self.reader(create=True)
        created = C.save_entry(dict(values={"department": self.code+" NEW"}))
        self.assertTrue(frappe.db.exists(C.TYPE, created["name"]))
        self.assertFalse(C.get_entry(created["name"])["can_state"])

    def test_owner_only_global_permission_cannot_change_other_owner(self):
        user = self.reader(state=True)
        frappe.set_user("Administrator")
        role = self.code + " role"
        frappe.db.set_value("Custom DocPerm", {"parent": C.TYPE, "role": role, "permlevel": 1}, "if_owner", 1)
        frappe.clear_cache()
        frappe.set_user(user.name)
        self.assertFalse(C.get_entry(self.doc.name)["can_state"])
        with self.assertRaises(frappe.PermissionError):
            C.preview_action(self.doc.name, "state")

    def test_native_master_name_cannot_bypass_rename_protection(self):
        self.doc.department += " Bypass"
        with self.assertRaisesRegex(frappe.ValidationError, "改名操作"):
            self.doc.save()

    def test_strict_payload_and_optimistic_version(self):
        for values in ({"rehab_disabled": 1}, {"show_in_portal": 1}, {"owner": "Guest"}):
            with self.assertRaises(frappe.PermissionError):
                C.save_entry(dict(name=self.doc.name, modified=str(self.doc.modified), values=values))
        with self.assertRaises(frappe.TimestampMismatchError):
            C.run_action(dict(name=self.doc.name, modified="stale", action="delete", confirmed=True))
        with self.assertRaises(frappe.ValidationError):
            C.run_action(dict(name=self.doc.name, modified=str(self.doc.modified), action="delete"))

    def test_reversed_mapping_search_requires_native_organization_rights(self):
        org = self.organization()
        values = M.search_organizations(self.doc.name, keyword=self.code)
        self.assertIn(org.name, {r["value"] for r in values})
        M.save_mapping(dict(department=org.name, medical_department=self.doc.name, disabled=0))
        self.assertEqual(M.get_mappings(medical_department=self.doc.name)["total"], 1)
        self.reader()
        with self.assertRaises(frappe.PermissionError):
            M.get_mappings(medical_department=self.doc.name)
        with self.assertRaises(frappe.PermissionError):
            M.search_organizations(self.doc.name)

    def test_scope_applies_to_list_detail_and_actions(self):
        other = frappe.get_doc(dict(doctype=C.TYPE, department=self.code+" OTHER")).insert()
        self.reader(scope=True, state=True)
        self.assertEqual({r.name for r in C.get_entries()["data"]}, {self.doc.name})
        with self.assertRaises(frappe.PermissionError):
            C.get_entry(other.name)
        with self.assertRaises(frappe.PermissionError):
            C.preview_action(other.name, "state")

    def test_stopped_master_new_clinical_links_rejected_unchanged_retained(self):
        self.state()
        doc = frappe.get_doc(dict(doctype="Patient Encounter", medical_department=self.doc.name))
        with self.assertRaisesRegex(frappe.ValidationError, "全局停用"):
            C.guard_selection(doc)
        prior = frappe.get_doc(dict(doctype="Patient Encounter", medical_department=self.doc.name))
        with patch.object(doc, "get_doc_before_save", return_value=prior):
            C.guard_selection(doc)
        self.assertIn("rehab.medical_departments.guard_selection", frappe.get_hooks("doc_events")["Patient Encounter"]["validate"])

    def test_install_preserves_later_revocations_and_other_role_flags(self):
        from rehab import medical_department_install as I, system_admin_bootstrap as B
        role = B.baseline()["role"]["role_name"]
        others = frappe.get_all("Custom DocPerm", filters={"role": ["!=", role]}, fields="*", order_by="name")
        frappe.db.delete("Patch Log", {"patch": I.MARKER})
        I.install_permissions()
        self.assertEqual(others, frappe.get_all("Custom DocPerm", filters={"role": ["!=", role]}, fields="*", order_by="name"))
        frappe.db.set_value("Custom DocPerm", {"parent": C.TYPE, "role": role, "permlevel": 1}, "write", 0)
        I.install_permissions()
        self.assertEqual(frappe.db.get_value("Custom DocPerm", {"parent": C.TYPE, "role": role, "permlevel": 1}, "write"), 0)

    def test_guest_is_rejected(self):
        frappe.set_user("Guest")
        with self.assertRaises(frappe.AuthenticationError):
            C.get_entries()
