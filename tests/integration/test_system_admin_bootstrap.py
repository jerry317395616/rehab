"""Native integration checks; caller must initialize a muted isolated Frappe site.

Run with unittest after frappe.init/connect. Every case rolls back its changes.
Never run against a live clinical site.
"""
import copy
import json
import unittest
from unittest.mock import patch

import frappe
from rehab import system_admin_bootstrap as B


class SystemAdministratorBootstrapTests(unittest.TestCase):
    def setUp(self):
        assert frappe.local.site.startswith("test_")
        assert frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.set_user("Administrator")
        self.data = B.baseline()
        self.role = self.data["role"]["role_name"]
        self.assertTrue(frappe.db.exists("Role", self.role))
        self.identities = self.facts(["User", "Has Role", "User Permission", "Healthcare Practitioner"])
        for marker in (B.CREATED, B.ADOPTED, B.DELEGATION):
            frappe.db.delete("Patch Log", {"patch": marker})

    def tearDown(self):
        self.assertEqual(self.identities, self.facts(["User", "Has Role", "User Permission", "Healthcare Practitioner"]))
        frappe.db.rollback()
        frappe.clear_cache()

    def facts(self, doctypes):
        return {dt: json.dumps(frappe.get_all(dt, fields="*", order_by="name"), sort_keys=True, default=str) for dt in doctypes}

    def fresh(self, keep_role=False):
        for table in ("DocPerm", "Custom DocPerm"):
            frappe.db.delete(table, {"role": self.role})
        if frappe.db.exists("DocType", B.GRANT):
            for name in frappe.get_all(B.GRANT, filters={"manager_role": self.role}, pluck="name"):
                doc = frappe.get_doc(B.GRANT, name)
                for df in doc.meta.get_table_fields():
                    frappe.db.delete(df.options, {"parenttype": B.GRANT, "parent": name})
                frappe.db.delete(B.GRANT, {"name": name})
        if not keep_role:
            frappe.db.delete("Role", {"name": self.role})
        frappe.clear_cache()

    def other_roles(self):
        result = {}
        for dt in self.data["permissions"]:
            custom = frappe.get_all("Custom DocPerm", filters={"parent": dt}, fields="*")
            rows = custom or frappe.get_all("DocPerm", filters={"parent": dt}, fields="*")
            result[dt] = sorted([
                {"role": r.role, **{f: int(r.get(f) or 0) for f in B.RULE_FIELDS}}
                for r in rows if r.role != self.role
            ], key=lambda r: (r["role"], r["permlevel"], r["if_owner"]))
        return result

    def assert_snapshot(self):
        for dt, expected in self.data["permissions"].items():
            rows = frappe.get_all("Custom DocPerm", filters={"parent": dt, "role": self.role}, fields=list(B.RULE_FIELDS), order_by="permlevel,if_owner")
            self.assertEqual([{k: int(r.get(k) or 0) for k in B.RULE_FIELDS} for r in rows], expected, dt)

    def test_fresh_defaults_match_all_native_rules_and_preserve_other_roles(self):
        self.fresh()
        other = self.other_roles()
        standard = self.facts(["DocPerm"])
        B.install()
        self.assert_snapshot()
        self.assertEqual(self.other_roles(), other)
        self.assertEqual(self.facts(["DocPerm"]), standard)
        self.assertTrue(B.done(B.CREATED))
        self.assertFalse(B.done(B.ADOPTED))
        self.assertTrue(frappe.db.exists(B.GRANT, {"manager_role": self.role}))

    def test_hooks_run_after_metadata_on_install_and_migrate(self):
        hooks = frappe.get_hooks(app_name="rehab")
        for name in ("after_install", "after_migrate"):
            self.assertIn("rehab.system_admin_bootstrap.install", hooks[name])
            self.assertLess(hooks[name].index("rehab.system_admin_bootstrap.install"),
                            hooks[name].index("rehab.order_classification_install.install"))

    def test_repeated_install_is_idempotent(self):
        self.fresh()
        B.install()
        before = self.facts(["Role", "Custom DocPerm", B.GRANT, "Patch Log"])
        B.install()
        self.assertEqual(before, self.facts(list(before)))

    def test_existing_role_is_adopted_without_rewriting_any_permissions(self):
        before = self.facts(["Role", "DocPerm", "Custom DocPerm", B.GRANT])
        B.install()
        B.install()
        self.assertEqual(before, self.facts(list(before)))
        self.assertTrue(B.done(B.ADOPTED))

    def test_existing_deliberately_empty_role_stays_empty(self):
        self.fresh(keep_role=True)
        B.install()
        self.assertFalse(frappe.db.exists("Custom DocPerm", {"role": self.role}))
        self.assertFalse(frappe.db.exists(B.GRANT, {"manager_role": self.role}))
        self.assertTrue(B.done(B.ADOPTED))

    def test_later_revocation_and_delegation_changes_survive_migrate(self):
        self.fresh()
        B.install()
        frappe.db.set_value("Custom DocPerm", {"parent": "Rehab Order", "role": self.role, "permlevel": 0}, "report", 0)
        frappe.db.delete("Custom DocPerm", {"parent": "User", "role": self.role})
        grant = frappe.db.get_value(B.GRANT, {"manager_role": self.role}, "name")
        frappe.db.set_value(B.GRANT, grant, "can_edit", 0)
        before = self.facts(["Role", "Custom DocPerm", B.GRANT])
        B.install()
        self.assertEqual(before, self.facts(list(before)))

    def test_deleted_role_is_not_recreated(self):
        self.fresh()
        B.install()
        frappe.db.delete("Role", {"name": self.role})
        B.install()
        self.assertFalse(frappe.db.exists("Role", self.role))

    def test_disabled_role_is_not_reenabled(self):
        self.fresh()
        B.install()
        frappe.db.set_value("Role", self.role, "disabled", 1)
        B.install()
        self.assertEqual(frappe.db.get_value("Role", self.role, "disabled"), 1)

    def test_optional_ione_can_arrive_later_without_expanding_modules(self):
        self.fresh()
        original = frappe.db.exists
        with patch.object(frappe.db, "exists", side_effect=lambda dt, *a, **kw: False if dt == "DocType" and a and a[0] == B.GRANT else original(dt, *a, **kw)):
            B.install()
        self.assert_snapshot()
        self.assertFalse(B.done(B.DELEGATION))
        B.install()
        self.assertTrue(B.done(B.DELEGATION))
        grant = frappe.get_doc(B.GRANT, frappe.db.get_value(B.GRANT, {"manager_role": self.role}, "name"))
        self.assertTrue({r.module for r in grant.modules} <= set(self.data["permission_administration"]["modules"]))

    def test_existing_optional_delegation_is_not_overwritten(self):
        self.fresh()
        original = frappe.db.exists
        with patch.object(frappe.db, "exists", side_effect=lambda dt, *a, **kw: False if dt == "DocType" and a and a[0] == B.GRANT else original(dt, *a, **kw)):
            B.install()
        frappe.get_doc(dict(doctype=B.GRANT, manager_role=self.role, enabled=0, can_edit=0, modules=[dict(module="Rehab")])).insert(ignore_permissions=True)
        before = self.facts([B.GRANT])
        B.install()
        self.assertEqual(before, self.facts([B.GRANT]))

    def test_invalid_native_right_rolls_back_without_partial_defaults(self):
        self.fresh()
        bad = copy.deepcopy(self.data)
        bad["permissions"]["Rehab Order Item"][0]["submit"] = 1
        before = self.facts(["Role", "Custom DocPerm", "Patch Log"])
        with patch.object(B, "baseline", return_value=bad), self.assertRaises(frappe.ValidationError):
            B.install()
        self.assertEqual(before, self.facts(list(before)))

    def test_missing_dependency_prevents_partial_defaults(self):
        self.fresh()
        bad = copy.deepcopy(self.data)
        bad["permissions"]["Missing Rehab Dependency"] = bad["permissions"]["Rehab Order"]
        before = self.facts(["Role", "Custom DocPerm", "Patch Log"])
        with patch.object(B, "baseline", return_value=bad), self.assertRaises(frappe.ValidationError):
            B.install()
        self.assertEqual(before, self.facts(list(before)))
