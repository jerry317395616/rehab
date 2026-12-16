"""Run on an isolated Frappe site with the rehabilitation jobs installed."""
import unittest
from uuid import uuid4

import frappe

from rehab import console_job_roles as api
from rehab.role_catalog import JOBS
from rehab import system_admin_bootstrap as bootstrap


class RehabConsoleRoleTests(unittest.TestCase):
    def setUp(self):
        assert frappe.local.site.startswith("test_") and frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.set_user("Administrator")
        frappe.db.savepoint("rehab_role_scope")
        self.addCleanup(self.undo)
        manager = "康复系统管理员"
        if not frappe.db.exists("Custom DocPerm", {"parent": "Role", "role": manager}):
            defaults = bootstrap.baseline()
            bootstrap.seed_permissions({**defaults, "permissions": {"Role": defaults["permissions"]["Role"]}})
        account = frappe.get_doc(dict(doctype="User", email=uuid4().hex + "@example.invalid", first_name="角色验证",
                                      send_welcome_email=0, roles=[dict(role=manager)])).insert()
        frappe.set_user(account.name)

    def undo(self):
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="rehab_role_scope")
        frappe.clear_cache(doctype="Role")

    def test_manager_scope_applies_before_search_count_and_pagination(self):
        first = api.get_roles(page_size=3)
        second = api.get_roles(page_size=3, current=2)
        self.assertEqual((first["total"], second["total"]), (len(JOBS), len(JOBS)))
        self.assertEqual({r["name"]: r["label"] for r in first["data"] + second["data"]}, JOBS)
        self.assertEqual(api.read_roles(keyword="System Manager")["total"], 0)
        for query in ("开单医师", "Rehab Physician"):
            result = api.get_roles(keyword=query)
            self.assertEqual((result["total"], result["data"][0]["name"]), (1, "Rehab Physician"))
        self.assertEqual(api.get_role("Rehab Physician")["label"], "开单医师")
        self.assertFalse(api.get_options()["can_create"])

    def test_role_details_permissions_and_actions_reject_an_unrelated_role(self):
        name = "System Manager"
        for call, args in [(api.get_role, (name,)), (api.get_context, (name,)), (api.get_catalog, (name,)),
                           (api.permission_context, (name, "Role")), (api.preview_change, ({"role": name},)),
                           (api.save_role, ({"role": name},)), (api.delete_role, ({"role": name},)),
                           (api.preview_permissions, ({"role": name},)), (api.save_permissions, ({"role": name},)),
                           (api.rename_role, ({"role":name},)), (api.create_role, ({"values":{"role_name":"New Other"}},))]:
            with self.subTest(method=call.__name__), self.assertRaises(frappe.PermissionError):
                call(*args)

    def test_site_administrator_keeps_native_role_access(self):
        frappe.set_user("Administrator")
        self.assertEqual(api.get_role("System Manager")["name"], "System Manager")
        self.assertGreater(api.get_roles(page_size=1)["total"], len(JOBS))

    def test_business_permissions_intersect_delegated_modules_with_the_two_apps(self):
        from rehab.console.console_permission_policy import provision_business_manager

        account, role = frappe.session.user, "Rehab Therapist"
        allowed = ("Rehab Order Item", "Healthcare Practitioner")
        other = "Sales Invoice"
        modules = {frappe.db.get_value("DocType", name, "module") for name in (*allowed, other)}
        frappe.set_user("Administrator")
        provision_business_manager("康复系统管理员", modules=modules)
        self.assertIn(other, {row["doctype"] for row in api.get_catalog(role)["objects"]})
        frappe.set_user(account)
        objects = api.get_catalog(role)["objects"]
        self.assertEqual({row["app"] for row in objects}, {"healthcare", "rehab"})
        for name in allowed:
            self.assertIn(name, {row["doctype"] for row in objects})
            self.assertEqual(api.permission_context(role, name)["doctype"], name)
        with self.assertRaises(frappe.PermissionError):
            api.permission_context(role, other)
        changes = [{"doctype": name, "version": "", "rules": []} for name in (allowed[0], other)]
        for method in (api.preview_permissions, api.save_permissions):
            with self.subTest(method=method.__name__), self.assertRaises(frappe.PermissionError):
                method(frappe.as_json({"role": role, "changes": changes}))

        # Removing delegated Healthcare access also removes it from this narrower catalog.
        frappe.set_user("Administrator")
        provision_business_manager("康复系统管理员", modules=["Rehab"])
        frappe.set_user(account)
        self.assertEqual({row["app"] for row in api.get_catalog(role)["objects"]}, {"rehab"})
        with self.assertRaises(frappe.PermissionError):
            api.permission_context(role, allowed[1])
