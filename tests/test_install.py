"""Installer contract tests; real schema/permission checks run on an isolated site."""

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class InstallationTests(unittest.TestCase):
    def setUp(self):
        self.roles = {}
        self.fields = {}
        self.permissions = {
            name: [types.SimpleNamespace(role="Existing Clinician", permlevel=0, read=1, write=1)]
            for name in ("Patient", "Medical Department", "Therapy Type", "Company", "Patient Assessment Template")
        }
        self.role_inserts = []
        self.permission_calls = []
        self.field_batches = []
        fake = types.ModuleType("frappe")
        fake._ = lambda value: value
        fake.db = types.SimpleNamespace(exists=lambda doctype, name: name in self.roles)
        fake.get_doc = self.get_doc
        fake.get_meta = self.get_meta
        fake.clear_cache = lambda **kwargs: None
        fake.throw = lambda message, **kwargs: self.throw(message)
        permissions = types.ModuleType("frappe.permissions")
        permissions.add_permission = self.add_permission
        custom_field = types.ModuleType("frappe.custom.doctype.custom_field.custom_field")
        custom_field.create_custom_fields = self.create_custom_fields
        self.module_patch = patch.dict(sys.modules, {
            "frappe": fake,
            "frappe.permissions": permissions,
            "frappe.custom.doctype.custom_field.custom_field": custom_field,
        })
        self.module_patch.start()
        spec = importlib.util.spec_from_file_location(
            "rehab_install_under_test", Path(__file__).parents[1] / "rehab" / "install.py"
        )
        self.installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.installer)

    def tearDown(self):
        self.module_patch.stop()

    def get_doc(self, values):
        # The installer may only create missing Role records. A business-record
        # or site-setting write is a test failure, not a no-op in this fake.
        self.assertEqual(values["doctype"], "Role")
        def insert(ignore_permissions=False):
            self.assertTrue(ignore_permissions)
            self.roles[values["role_name"]] = dict(values)
            self.role_inserts.append(dict(values))
        return types.SimpleNamespace(insert=insert)

    def get_meta(self, doctype):
        return types.SimpleNamespace(
            permissions=self.permissions.get(doctype, []),
            get_field=lambda name: self.fields.get((doctype, name)),
        )

    @staticmethod
    def throw(message):
        raise ValueError(message)

    def add_permission(self, doctype, role, permlevel, ptype):
        self.assertEqual((permlevel, ptype), (0, "read"))
        self.permission_calls.append((doctype, role, permlevel, ptype))
        self.permissions[doctype].append(
            types.SimpleNamespace(role=role, permlevel=permlevel, read=1)
        )

    def create_custom_fields(self, values, update):
        self.assertFalse(update, "Existing site customizations must not be overwritten")
        self.field_batches.append(values)
        for doctype, fields in values.items():
            for field in fields:
                self.fields[(doctype, field["fieldname"])] = types.SimpleNamespace(**field)

    def test_before_install_creates_roles_only(self):
        self.installer.before_install()
        self.assertEqual(set(self.roles), set(self.installer.REHAB_ROLES))
        self.assertEqual(self.fields, {})
        self.assertEqual(self.permission_calls, [])

    def test_install_and_migrate_are_idempotent(self):
        self.installer.after_install()
        first = (len(self.role_inserts), len(self.permission_calls), len(self.field_batches))
        self.installer.after_migrate()
        self.assertEqual(first, (6, 30, 1))
        self.assertEqual(first, (len(self.role_inserts), len(self.permission_calls), len(self.field_batches)))
        self.assertEqual(len(self.fields), 3)

    def test_existing_role_and_existing_permissions_are_preserved(self):
        self.roles["Rehab Manager"] = {"desk_access": 0, "disabled": 1}
        owner_rule = types.SimpleNamespace(
            role="Rehab Therapist", permlevel=0, if_owner=1, read=1
        )
        self.permissions["Patient"].append(owner_rule)
        original = list(self.permissions["Patient"])
        self.installer.after_install()
        self.assertEqual(self.roles["Rehab Manager"], {"desk_access": 0, "disabled": 1})
        self.assertEqual(self.permissions["Patient"][:2], original)
        self.assertNotIn(("Patient", "Rehab Therapist", 0, "read"), self.permission_calls)

    def test_permissions_use_frappe_copying_api_without_reset(self):
        self.installer.ensure_master_permissions()
        self.assertEqual(len(self.permission_calls), 30)
        for rules in self.permissions.values():
            self.assertEqual(rules[0].role, "Existing Clinician")
            self.assertEqual(rules[0].write, 1)
        # No direct database writes, reset_perms or broad rights exist on this
        # fake: such calls would fail instead of bypassing the preserving API.

    def test_compatible_existing_field_is_not_rewritten(self):
        original = types.SimpleNamespace(fieldtype="Link", options="Rehab Order", label="Local label")
        self.fields[("Therapy Plan", "rehab_order")] = original
        self.installer.ensure_order_links()
        self.assertIs(self.fields[("Therapy Plan", "rehab_order")], original)
        self.assertNotIn("Therapy Plan", self.field_batches[0])

    def test_incompatible_field_stops_before_any_field_write(self):
        self.fields[("Sales Invoice Item", "rehab_order")] = types.SimpleNamespace(
            fieldtype="Data", options=""
        )
        with self.assertRaisesRegex(ValueError, "Sales Invoice Item.rehab_order"):
            self.installer.ensure_order_links()
        self.assertEqual(self.field_batches, [])

    def test_new_fields_do_not_skip_user_permissions_or_copy_authorization(self):
        self.installer.ensure_order_links()
        for field in self.fields.values():
            self.assertEqual(field.options, "Rehab Order")
            self.assertEqual(field.no_copy, 1)
            self.assertFalse(getattr(field, "ignore_user_permissions", False))


if __name__ == "__main__":
    unittest.main()
