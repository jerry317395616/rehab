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
        self.permission_updates = []
        self.permissions_by_name = {}
        self.rights = ("read", "select", "write", "create", "delete", "submit", "cancel",
                       "amend", "print", "email", "report", "import", "export", "share",
                       "custom_approve")
        self.field_batches = []
        fake = types.ModuleType("frappe")
        fake._ = lambda value: value
        fake.db = types.SimpleNamespace(exists=lambda doctype, name: name in self.roles,
                                        get_value=lambda doctype,name,field: self.roles.get(name,{}).get(field),
                                        table_exists=lambda doctype: False)
        fake.get_doc = self.get_doc
        fake.get_meta = self.get_meta
        fake.clear_cache = lambda **kwargs: None
        fake.throw = lambda message, **kwargs: self.throw(message)
        permissions = types.ModuleType("frappe.permissions")
        permissions.add_permission = self.add_permission
        permissions.get_rights = lambda doctype: self.rights
        custom_docperm = types.ModuleType("frappe.core.doctype.custom_docperm.custom_docperm")
        custom_docperm.update_custom_docperm = self.update_custom_docperm
        custom_field = types.ModuleType("frappe.custom.doctype.custom_field.custom_field")
        custom_field.create_custom_fields = self.create_custom_fields
        # This fixture covers role/permission grants only. Actual duration
        # metadata migration is verified on the isolated Frappe site.
        execution_install=types.ModuleType('rehab.execution_install');execution_install.ensure_precision=lambda:None
        self.module_patch = patch.dict(sys.modules, {
            "frappe": fake,
            "frappe.permissions": permissions,
            "frappe.core.doctype.custom_docperm.custom_docperm": custom_docperm,
            "frappe.custom.doctype.custom_field.custom_field": custom_field,
            'rehab.execution_install':execution_install,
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
        name = "new-rule-" + str(len(self.permission_calls))
        # Real Frappe 17's Custom DocPerm default is export=1. Also model a
        # future/custom capability default to ensure read-only stays explicit.
        row = types.SimpleNamespace(name=name, role=role, permlevel=permlevel,
                                    read=1, select=0, export=1, custom_approve=1, mask=1)
        self.permissions[doctype].append(row)
        self.permissions_by_name[name] = row
        return name

    def update_custom_docperm(self, name, values):
        self.assertIn(name, self.permissions_by_name, "Only a newly returned permission row may be narrowed")
        self.permission_updates.append((name, dict(values)))
        for field, value in values.items():
            setattr(self.permissions_by_name[name], field, value)

    def create_custom_fields(self, values, update):
        self.assertFalse(update, "Existing site customizations must not be overwritten")
        self.field_batches.append(values)
        for doctype, fields in values.items():
            for field in fields:
                self.fields[(doctype, field["fieldname"])] = types.SimpleNamespace(**field)

    def test_before_install_creates_roles_only(self):
        self.installer.before_install()
        self.assertEqual(set(self.roles), set(self.installer.REHAB_ROLES)|{self.installer.DISPLAY_ROLE,'Rehab Patient Portal','Rehab Checkin Terminal'})
        self.assertEqual(self.roles['Rehab Checkin Terminal']['desk_access'],0)
        self.assertEqual(self.roles['Rehab Patient Portal']['desk_access'],0)
        self.assertEqual(self.fields, {})
        self.assertEqual(self.permission_calls, [])

    def test_install_and_migrate_are_idempotent(self):
        self.installer.after_install()
        first = (len(self.role_inserts), len(self.permission_calls), len(self.field_batches), len(self.permission_updates))
        self.installer.after_migrate()
        self.assertEqual(first, (13, 30, 2, 30))
        self.assertEqual(first, (len(self.role_inserts), len(self.permission_calls), len(self.field_batches), len(self.permission_updates)))
        self.assertEqual(len(self.fields), 5)

    def test_patient_role_cannot_inherit_desk_or_clinical_permissions(self):
        self.installer.after_install()
        self.assertEqual(self.roles['Rehab Patient Portal']['desk_access'],0)
        self.assertFalse(any(row[1]=='Rehab Patient Portal' for row in self.permission_calls))

    def test_terminal_role_has_no_desk_or_native_clinical_grants(self):
        self.installer.after_install()
        self.assertEqual(self.roles['Rehab Checkin Terminal']['desk_access'],0)
        self.assertFalse(any(row[1]=='Rehab Checkin Terminal' for row in self.permission_calls))

    def test_existing_terminal_desk_role_conflict_is_not_overwritten(self):
        self.roles['Rehab Checkin Terminal']={'desk_access':1}
        with self.assertRaises(ValueError):self.installer.ensure_roles()
        self.assertEqual(self.roles['Rehab Checkin Terminal'],{'desk_access':1})

    def test_conflicting_existing_patient_role_is_not_silently_changed(self):
        self.roles['Rehab Patient Portal']={'desk_access':1}
        with self.assertRaises(ValueError):self.installer.ensure_roles()
        self.assertEqual(self.roles['Rehab Patient Portal'],{'desk_access':1})

    def test_existing_role_and_existing_permissions_are_preserved(self):
        self.roles["Rehab Manager"] = {"desk_access": 0, "disabled": 1}
        owner_rule = types.SimpleNamespace(
            role="Rehab Therapist", permlevel=0, if_owner=1, read=1, export=1, write=1
        )
        self.permissions["Patient"].append(owner_rule)
        original = list(self.permissions["Patient"])
        self.installer.after_install()
        self.assertEqual(self.roles["Rehab Manager"], {"desk_access": 0, "disabled": 1})
        self.assertEqual(self.permissions["Patient"][:2], original)
        self.assertNotIn(("Patient", "Rehab Therapist", 0, "read"), self.permission_calls)
        self.assertEqual((owner_rule.export, owner_rule.write, owner_rule.if_owner), (1, 1, 1))

    def test_permissions_use_frappe_copying_api_without_reset(self):
        self.installer.ensure_master_permissions()
        self.assertEqual(len(self.permission_calls), 30)
        for rules in self.permissions.values():
            self.assertEqual(rules[0].role, "Existing Clinician")
            self.assertEqual(rules[0].write, 1)
        self.assertEqual(len(self.permission_updates), 30)
        # Only the freshly returned permission rows may be narrowed through
        # Frappe's update helper; existing/copied rules must remain intact.

    def test_frappe_export_default_and_other_new_capabilities_are_removed(self):
        self.installer.ensure_master_permissions()
        for row in self.permissions_by_name.values():
            self.assertEqual((row.read, row.select), (1, 0))
            for right in (*self.rights, "mask"):
                if right not in ("read", "select"):
                    self.assertEqual(getattr(row, right), 0, right)
        for _, values in self.permission_updates:
            self.assertNotIn("read", values)
            self.assertNotIn("select", values)

    def test_add_permission_none_return_never_updates_an_existing_rule(self):
        # Simulate another migration creating the rule after the metadata read:
        # Frappe returns None, and the installer must not identify/reset it by role.
        with patch("frappe.permissions.add_permission", return_value=None):
            self.installer.ensure_master_permissions()
        self.assertEqual(self.permission_updates, [])

    def test_compatible_existing_field_is_not_rewritten(self):
        original = types.SimpleNamespace(fieldtype="Link", options="Rehab Order", label="Local label")
        self.fields[("Therapy Plan", "rehab_order")] = original
        self.installer.ensure_order_links()
        self.assertIs(self.fields[("Therapy Plan", "rehab_order")], original)
        self.assertNotIn("Therapy Plan", self.field_batches[0])

    def test_scoring_pointer_field_conflict_preserves_existing_configuration(self):
        key=('Patient Assessment Template','rehab_scoring_profile_json')
        for values in (dict(fieldtype='Data',options='',read_only=1,no_copy=1),
                       dict(fieldtype='Code',options='JSON',read_only=0,no_copy=1),
                       dict(fieldtype='Code',options='JSON',read_only=1,no_copy=0)):
            original=types.SimpleNamespace(**values);self.fields[key]=original
            with self.assertRaisesRegex(ValueError,'冲突'):self.installer.ensure_assessment_scoring()
            self.assertIs(self.fields[key],original);self.assertEqual(self.field_batches,[])

    def test_compatible_scoring_pointer_field_is_not_rewritten(self):
        key=('Patient Assessment Template','rehab_scoring_profile_json')
        original=types.SimpleNamespace(fieldtype='Code',options='JSON',read_only=1,no_copy=1,label='Local label')
        self.fields[key]=original;self.installer.ensure_assessment_scoring()
        self.assertIs(self.fields[key],original);self.assertEqual(self.field_batches,[])

    def test_incompatible_field_stops_before_any_field_write(self):
        self.fields[("Sales Invoice Item", "rehab_order")] = types.SimpleNamespace(
            fieldtype="Data", options=""
        )
        with self.assertRaisesRegex(ValueError, "Sales Invoice Item.rehab_order"):
            self.installer.ensure_order_links()
        self.assertEqual(self.field_batches, [])

    def test_new_fields_do_not_skip_user_permissions_or_copy_authorization(self):
        self.installer.ensure_order_links()
        for key,field in self.fields.items():
            self.assertEqual(field.options, "Rehab Treatment Task" if key[1]=='rehab_treatment_task' else "Rehab Order")
            self.assertEqual(field.no_copy, 1)
            self.assertFalse(getattr(field, "ignore_user_permissions", False))


if __name__ == "__main__":
    unittest.main()
