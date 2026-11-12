"""Keep existing scope semantics and prevent master edits stranding active work."""

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


class Invalid(Exception):
    pass


class Doc(dict):
    __getattr__ = dict.get


class StaffProjectScopeTest(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        package = types.ModuleType("rehab")
        package.__path__ = [str(root / "rehab")]
        frappe = self.frappe = types.ModuleType("frappe")
        frappe.whitelist = lambda **kw: lambda fn: fn
        frappe.get_all = Mock(return_value=[])
        frappe.db = types.SimpleNamespace(sql=Mock(return_value=[]))
        frappe.qb = types.SimpleNamespace(get_query=Mock())
        frappe.qb.get_query.return_value.run.return_value = []
        utils = types.ModuleType("frappe.utils")
        utils.get_datetime = Mock()
        utils.now_datetime = Mock()
        assessment = types.ModuleType("rehab.assessment_api")
        assessment._visible_link = Mock()
        rules = types.ModuleType("rehab.assessment_rules")
        rules.digest = Mock()
        masters = types.ModuleType("rehab.care_masters")
        masters.RetainedDocument = object
        writes = types.ModuleType("rehab.scheduling_writes")
        writes.atomic_task_action = lambda fn: fn
        writes.controlled_write = lambda fn: fn
        access = types.ModuleType("rehab.charge_access")
        access.fail = lambda message, *args: (_ for _ in ()).throw(Invalid(message))
        self.modules = patch.dict(
            sys.modules,
            {
                "rehab": package,
                "frappe": frappe,
                "frappe.utils": utils,
                "rehab.assessment_api": assessment,
                "rehab.assessment_rules": rules,
                "rehab.care_masters": masters,
                "rehab.scheduling_writes": writes,
                "rehab.charge_access": access,
            },
        )
        self.modules.start()
        self.scope = self.load("rehab.staff_project_scope", root / "rehab/staff_project_scope.py")
        package.staff_project_scope = self.scope
        self.console = self.load(
            "rehab.staff_project_console", root / "rehab/staff_project_console.py"
        )

    def load(self, name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module

    def tearDown(self):
        self.modules.stop()
        for name in ("rehab.staff_project_scope", "rehab.staff_project_console"):
            sys.modules.pop(name, None)

    def profile(self, projects=(), mode="Restricted", mentor=None):
        return Doc(
            company="C",
            therapist="T",
            mentor=mentor,
            scope_mode=mode,
            projects=[Doc(therapy_type=name, allowed=allowed) for name, allowed in projects],
        )

    def test_empty_whitelist_denies_unlisted_projects(self):
        self.assertFalse(self.scope.local_rule(self.profile(), "P"))

    def test_child_write_context_requires_the_exact_parent(self):
        self.assertFalse(self.scope.is_managed(None))
        self.assertFalse(self.scope.is_managed("P"))
        with self.scope.managed_write("P"):
            self.assertTrue(self.scope.is_managed("P"))
            self.assertFalse(self.scope.is_managed("Q"))
        self.assertFalse(self.scope.is_managed("P"))

    def test_old_open_mode_and_missing_profile_keep_their_semantics(self):
        self.assertTrue(self.scope.local_rule(None, "P"))
        self.assertTrue(self.scope.local_rule(self.profile(mode="Exceptions"), "P"))

    def test_removed_row_overrides_open_mode(self):
        self.assertFalse(self.scope.local_rule(self.profile([("P", 0)], "Exceptions"), "P"))

    def test_unrelated_edit_does_not_lock_or_recheck_tasks(self):
        doc = self.profile([("P", 1)])
        self.console.guard_pending(doc, doc)
        self.frappe.db.sql.assert_not_called()

    def test_removal_cannot_strand_pending_task(self):
        self.frappe.db.sql.return_value = [Doc(therapy_type="P")]
        with self.assertRaisesRegex(Invalid, "待执行任务"):
            self.console.guard_pending(self.profile([("P", 0)]), self.profile([("P", 1)]))

    def test_new_whitelist_must_cover_existing_pending_work(self):
        self.frappe.db.sql.return_value = [Doc(therapy_type="P")]
        with self.assertRaises(Invalid):
            self.console.guard_pending(self.profile([("Q", 1)]), None)

    def test_adding_projects_preserves_pending_work(self):
        self.frappe.db.sql.return_value = [Doc(therapy_type="P")]
        self.console.guard_pending(self.profile([("P", 1), ("Q", 1)]), self.profile([("P", 1)]))

    def test_mentor_change_is_blocked_while_work_is_pending(self):
        self.frappe.db.sql.return_value = [Doc(therapy_type="P")]
        with self.assertRaises(Invalid):
            self.console.guard_pending(
                self.profile([("P", 1)], mentor="M2"), self.profile([("P", 1)], mentor="M1")
            )

    def test_teacher_scope_change_checks_mentees_too(self):
        self.frappe.qb.get_query.return_value.run.return_value = [Doc(therapist="I")]
        self.console.guard_pending(self.profile([("P", 0)]), self.profile([("P", 1)]))
        self.assertEqual(self.frappe.db.sql.call_args.args[1]["people"], ("I", "T"))


if __name__ == "__main__":
    unittest.main()
