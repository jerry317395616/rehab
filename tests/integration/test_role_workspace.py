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
        diagnosis = api.diagnose(user)
        self.assertEqual(diagnosis["special_visibility"], "full")
        row = next(r for r in diagnosis["special"] if r["key"] == key)
        self.assertTrue(row["active"] and row["expires_soon"])
        self.assertFalse(row["expired"])
        frappe.db.set_value(
            api.GRANT,
            {"account": user, "function_key": key},
            "valid_until",
            frappe.utils.add_days(frappe.utils.today(), -1),
        )
        self.assertNotIn(key, assigned_functions(user))
        self.assertTrue(next(r for r in api.diagnose(user)["special"] if r["key"] == key)["expired"])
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
            diagnosis = api.diagnose(user)
            self.assertFalse(diagnosis["special"])
            self.assertEqual(diagnosis["special_visibility"], "unavailable")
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

    def test_scopes_apply_only_to_rehab_requests(self):
        from rehab import role_policy as policy, role_scope as scope
        from unittest.mock import patch
        from types import SimpleNamespace

        user = self.person(PHYSICIAN)
        context = policy.scope(PHYSICIAN)
        data = dict(
            role=PHYSICIAN,
            event="数据权限",
            reason="范围验收",
            version=context["version"],
            rule=dict(mode="仅本人"),
        )
        token = policy.preview(data)["token"]
        with self.assertRaises(frappe.TimestampMismatchError):
            policy.save({**data, "reason": "已改变", "token": token})
        policy.save({**data, "token": token})
        self.assertEqual(policy.scope(PHYSICIAN)["rule"]["mode"], "仅本人")
        with self.assertRaises(frappe.TimestampMismatchError):
            policy.save({**data, "token": token})
        self.assertEqual(api.history(PHYSICIAN)["data"][0]["scope"]["after"], "仅本人")
        frappe.set_user(user)
        with patch.object(
            frappe.local,
            "request",
            SimpleNamespace(path="/api/method/rehab.doctor_workstation.get_patient_choices"),
            create=True,
        ):
            self.assertEqual(scope.query(user, doctype="Patient Encounter"), "1=0")
            doc = frappe.get_doc(dict(doctype="Patient Encounter", company="A", practitioner="P"))
            self.assertFalse(scope.permission(doc))
            with self.assertRaises(frappe.PermissionError):
                scope.guard(doc)
            self.assertIn(
                "rehab.role_scope.query",
                frappe.get_hooks("permission_query_conditions")["Patient Encounter"],
            )
        with patch.object(
            frappe.local, "request", SimpleNamespace(path="/api/resource/Patient"), create=True
        ):
            self.assertEqual(scope.query(user, doctype="Patient Encounter"), "")
        with self.assertRaises(frappe.PermissionError):
            policy.scope(PHYSICIAN)
        rule = dict(company="A", departments=["康复科"])
        self.assertTrue(
            scope.matches(
                frappe._dict(doctype="Rehab Order", company="A", clinical_department="康复科"),
                [rule],
            )
        )
        self.assertFalse(
            scope.matches(
                frappe._dict(doctype="Rehab Order", company="B", clinical_department="康复科"),
                [rule],
            )
        )
        self.assertFalse(
            scope.matches(
                frappe._dict(doctype="Rehab Order", company="A", clinical_department="其他科"),
                [rule],
            )
        )

    def test_policy_versions(self):
        from rehab import role_policy as policy

        versions = policy.versions(THERAPIST)
        data = dict(event="岗位模板", role=THERAPIST, reason="基线", version=versions["version"])
        policy.save({**data, "token": policy.preview(data)["token"]})
        key = policy.versions(THERAPIST)["data"][0].name
        self.assertEqual(policy.compare(THERAPIST, key)["changes"], [])
        with self.assertRaises(frappe.ValidationError):
            policy.compare(PHYSICIAN, key)
        self.assertIsInstance(policy.compare(THERAPIST)["changes"], list)
        self.assertTrue(api.history(THERAPIST)["data"][0]["count"] > 0)

    def test_individual_expiry_and_reversal(self):
        user = self.person(PHYSICIAN)
        key = "Rehab Clinical Reviewer"
        data = dict(
            action="grant", key=key, user=user, reason="复核验收", until=frappe.utils.today()
        )
        api.apply_change({**data, "token": api.preview(data)["token"]})
        self.assertEqual(api.specials(keyword=user, state="soon")["total"], 1)
        record = api.history(user=user)["data"][0]
        self.assertEqual(record["special"]["key"], key)
        rollback = dict(action="revoke", user=user, key=key, restore=record.name, reason="结束复核")
        api.apply_change({**rollback, "token": api.preview(rollback)["token"]})
        self.assertNotIn(key, assigned_functions(user))
        self.assertEqual(api.specials(keyword=user, state="off")["total"], 1)

    def test_member_history_both_entry_points(self):
        from rehab import personnel_jobs as jobs

        user = self.person(THERAPIST)
        ctx = jobs.get_jobs(user)
        jobs.save_jobs(dict(user=user, modified=ctx["modified"], roles=[THERAPIST, BOOKING]))
        entry = api.history(BOOKING, user)["data"][0]
        self.assertEqual(entry["event"], "添加成员")
        args = dict(role=BOOKING, users=[user], action="remove", reason="恢复", restore=entry.name)
        api.apply_change({**args, "token": api.preview(args)["token"]})
        self.assertNotIn(BOOKING, frappe.get_roles(user))
        self.assertIn(THERAPIST, frappe.get_roles(user))
        self.assertEqual(len(api.history(BOOKING, user)["data"]), 2)

    def test_history_scope_restoration_and_controlled_export(self):
        from rehab import role_policy as policy, role_history as audit
        from frappe.utils import today

        user = self.person(PHYSICIAN)
        before = policy.scope(PHYSICIAN)
        update = dict(
            role=PHYSICIAN,
            event="数据权限",
            version=before["version"],
            reason="=SUM(A1:A5)",
            rule=dict(mode="仅本人"),
        )
        policy.save(dict(**update, token=policy.preview(update)["token"]))
        filters = dict(
            role=PHYSICIAN, risk="high", actor="Administrator", date_from=today(), date_to=today()
        )
        row = api.history(**filters)["data"][0]
        self.assertTrue(row.can_restore and row.high)
        self.assertEqual(row.limits["before"], before["rule"])
        self.assertFalse(api.history(**dict(filters, actor="no-match-here"))["data"])
        self.assertFalse(api.history(**dict(filters, account="no-match-here"))["data"])
        with self.assertRaises(frappe.ValidationError):
            api.history(date_from="2026-02-10", date_to="2026-02-01")
        export = dict(filters=filters, purpose="岗位审计隔离验收")
        draft = audit.export(export)
        self.assertGreaterEqual(draft["high"], 1)
        self.assertNotIn("csv", draft)
        with self.assertRaises(frappe.TimestampMismatchError):
            audit.export(dict(export, purpose="变更用途后重新预览", token=draft["token"]))
        csv = audit.export(dict(export, token=draft["token"]))["csv"]
        self.assertIn("'=SUM", csv)
        self.assertIn("仅本人", csv)
        self.assertTrue(audit.safe("  ＝1").startswith("'"))
        self.assertEqual(api.history()["data"][0].event, "审计导出")
        with self.assertRaises(frappe.TimestampMismatchError):
            audit.export(dict(export, token=draft["token"]))
        restore = dict(update, restore=row.name, version=row.name, rule=row.limits["before"])
        with self.assertRaises(frappe.PermissionError):
            policy.preview(dict(restore, rule=dict(mode="本机构")))
        token = policy.preview(restore)["token"]
        policy.save(dict(restore, token=token))
        self.assertEqual(policy.scope(PHYSICIAN)["rule"], before["rule"])
        self.assertEqual(api.history(**filters)["data"][0].restore, row.name)
        with self.assertRaises(frappe.TimestampMismatchError):
            policy.save(dict(restore, token=token))
        with self.assertRaises(frappe.PermissionError):
            api.diagnose(user, company="not-an-org")
        frappe.set_user(user)
        with self.assertRaises(frappe.PermissionError):
            audit.export(export)
        with self.assertRaises(frappe.PermissionError):
            api.history()

    def test_diagnose_all_jobs_and_restricted_exports(self):
        from rehab import role_history as audit

        for job in JOBS:
            user = self.person(job)
            info = api.diagnose(user, relation="other")
            self.assertTrue(any(a["role"] == job for a in info["actions"]))
            self.assertEqual(frappe.session.user, "Administrator")
        manager = self.person("康复系统管理员")
        frappe.set_user(manager)
        self.assertFalse(audit.can_export())
        with self.assertRaises(frappe.PermissionError):
            audit.export(dict(filters={}, purpose="非授权导出校验"))

    def test_export_requires_live_grant_and_rechecks_it_on_confirm(self):
        from rehab import role_history as audit

        manager = self.person("康复系统管理员")
        self.person(PHYSICIAN)
        args = dict(
            action="grant",
            key=audit.EXPORT,
            user=manager,
            reason="审核科室权限授权",
            until=frappe.utils.today(),
        )
        api.apply_change(dict(args, token=api.preview(args)["token"]))
        frappe.set_user(manager)
        self.assertTrue(api.history()["can_export"])
        request = dict(filters=dict(role=PHYSICIAN), purpose="岗位授权变更核查")
        token = audit.export(request)["token"]
        frappe.set_user("Administrator")
        args["action"] = "revoke"
        api.apply_change(dict(args, token=api.preview(args)["token"]))
        frappe.set_user(manager)
        self.assertFalse(api.history()["can_export"])
        with self.assertRaises(frappe.PermissionError):
            audit.export(dict(request, token=token))
