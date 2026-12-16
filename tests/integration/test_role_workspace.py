"""Transaction-only integration checks on a muted test site."""

import unittest
from uuid import uuid4
import frappe
from rehab import role_workspace as api, console_job_roles as roles
from rehab.role_catalog import JOBS, BOOKING, PHYSICIAN, THERAPIST
from rehab.function_access import assigned_functions


class RoleWorkspace(unittest.TestCase):
    def setUp(self):
        assert (
            frappe.local.site.startswith("test_")
            and frappe.conf.mute_emails
            and frappe.conf.pause_scheduler
        )
        frappe.set_user("Administrator")
        frappe.db.savepoint("role_case")
        self.addCleanup(self.undo)

    def undo(self):
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="role_case")
        frappe.clear_cache()

    def person(self, role):
        return (
            frappe.get_doc(
                dict(
                    doctype="User",
                    email=uuid4().hex + "@example.invalid",
                    first_name="岗位验收",
                    send_welcome_email=0,
                    roles=[dict(role=role)],
                )
            )
            .insert()
            .name
        )

    def test_members(self):
        users = [self.person(PHYSICIAN), self.person(PHYSICIAN)]
        info = api.overview()
        self.assertEqual([r["name"] for r in info["jobs"]], list(JOBS))
        self.assertGreaterEqual(info["people"], 2)
        self.assertEqual(api.people(PHYSICIAN, "members", users[0])["total"], 1)
        self.assertEqual(api.people(BOOKING, "candidates", users[0])["total"], 1)
        self.assertEqual(api.diagnose(users[0])["checks"][0]["name"], PHYSICIAN)
        args = dict(action="add", role=BOOKING, users=users, reason="轮转")
        token = api.preview(args)["token"]
        with self.assertRaises(frappe.TimestampMismatchError):
            api.apply_change({**args, "users": users[:1], "token": token})
        self.assertEqual(api.apply_change({**args, "token": token})["saved"], 2)
        for user in users:
            self.assertIn(PHYSICIAN, frappe.get_roles(user))
            self.assertIn(BOOKING, frappe.get_roles(user))
        self.assertEqual(len(api.history(BOOKING)["data"][:2]), 2)
        args["action"] = "remove"
        api.apply_change({**args, "token": api.preview(args)["token"]})
        self.assertNotIn(BOOKING, frappe.get_roles(users[0]))
        self.assertIn(PHYSICIAN, frappe.get_roles(users[0]))
        frappe.set_user(users[0])
        with self.assertRaises(frappe.PermissionError):
            api.overview()

    def test_special(self):
        user = self.person(PHYSICIAN)
        key = "Rehab Clinical Reviewer"
        args = dict(
            action="grant", key=key, user=user, reason="复核轮班", until=frappe.utils.today()
        )
        api.apply_change({**args, "token": api.preview(args)["token"]})
        self.assertIn(key, assigned_functions(user))
        self.assertNotIn(key, frappe.get_roles(user))
        frappe.db.set_value(
            api.GRANT,
            {"account": user, "function_key": key},
            "valid_until",
            frappe.utils.add_days(frappe.utils.today(), -1),
        )
        self.assertNotIn(key, assigned_functions(user))
        args["action"] = "revoke"
        api.apply_change({**args, "token": api.preview(args)["token"]})
        self.assertEqual(api.history(user=user)["data"][0]["event"], "撤销专项")

    def test_lock(self):
        self.person(THERAPIST)
        context = roles.get_context(THERAPIST)
        self.assertFalse(context["can_rename"] or context["can_delete"])
        with self.assertRaises(frappe.ValidationError):
            roles.preview_change(
                dict(
                    role=THERAPIST,
                    modified=str(context["role"]["modified"]),
                    values={"disabled": 1},
                )
            )
        with self.assertRaises(frappe.PermissionError):
            api.people("System Manager", "members")
        self.assertTrue(roles.get_catalog(THERAPIST)["template"]["features"])

    def test_delegated(self):
        from rehab import system_admin_bootstrap as bootstrap

        if not frappe.db.exists("Custom DocPerm", {"parent": "Role", "role": "康复系统管理员"}):
            defaults = bootstrap.baseline()
            bootstrap.seed_permissions(
                {**defaults, "permissions": {"Role": defaults["permissions"]["Role"]}}
            )
        user = self.person("康复系统管理员")
        frappe.set_user(user)
        self.assertTrue(roles.get_options()["jobs_only"])
        overview = api.overview()
        self.assertEqual(len(overview["jobs"]), 6)
        self.assertFalse(overview["can_special"])
        if overview["people"] is not None:
            self.assertEqual(api.people("康复系统管理员", "members", user)["total"], 1)
            self.assertFalse(api.diagnose(user)["special"])
        with self.assertRaises(frappe.PermissionError):
            api.preview(dict(action="grant", key="Rehab Refund Reviewer", user=user, reason="测试"))

    def test_permission_history_and_restore(self):
        from copy import deepcopy

        role = THERAPIST
        dt = "Rehab Treatment Task"
        initial = roles.permission_context(role, dt)
        edited = deepcopy(initial["rules"])
        rule = next(r for r in edited if not r["permlevel"] and not r["if_owner"])
        rule["rights"]["print"] = int(not rule["rights"]["print"])

        def apply(context, rules):
            change = dict(
                role=role, changes=[dict(doctype=dt, version=context["version"], rules=rules)]
            )
            preview = roles.preview_permissions(change)
            self.assertEqual(
                roles.save_permissions({**change, "token": preview["token"]})["saved"], 1
            )

        apply(initial, edited)
        history = api.history(role)["data"][0]["changes"][0]
        self.assertEqual(history["before"], initial["rules"])
        self.assertEqual(history["after"], edited)
        apply(roles.permission_context(role, dt), history["before"])
        self.assertEqual(roles.permission_context(role, dt)["rules"], initial["rules"])

    def test_protected_grants_and_member_race(self):
        user = self.person(BOOKING)
        with self.assertRaises(frappe.PermissionError):
            roles.permission_context(BOOKING, "Rehab Individual Authorization")
        with self.assertRaises(frappe.PermissionError):
            roles.permission_context(BOOKING, api.LOG)
        with self.assertRaises(frappe.PermissionError):
            api.preview(
                dict(
                    action="grant",
                    key="Rehab Patient Portal",
                    user=user,
                    reason="验收",
                    until=frappe.utils.today(),
                )
            )
        args = dict(action="add", role=THERAPIST, users=[user], reason="临时兼任")
        token = api.preview(args)["token"]
        frappe.db.set_value("User", user, "first_name", "变更")
        with self.assertRaises(frappe.TimestampMismatchError):
            api.apply_change({**args, "token": token})
        self.assertNotIn(THERAPIST, frappe.get_roles(user))
