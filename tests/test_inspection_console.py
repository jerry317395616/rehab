"""Native grants, ownership and immutable checklist versions protect console actions."""

import importlib.util
from datetime import date, datetime
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


class Denied(Exception):
    pass


class Doc(dict):
    __getattr__ = dict.get

    def __setattr__(self, k, v):
        self[k] = v


class InspectionPolicyTest(unittest.TestCase):
    def setUp(self):
        package = types.ModuleType("rehab")
        package.__path__ = [str(ROOT / "rehab")]
        fake = types.ModuleType("frappe")
        fake.whitelist = lambda **kw: lambda fn: fn
        fake.PermissionError = fake.ValidationError = Denied
        fake.session = Doc(user="operator")
        self.perms = [Doc(role="clinical-manager", permlevel=0, write=1, if_owner=0)]
        fake.get_meta = lambda dt: Doc(permissions=self.perms)
        utils = types.ModuleType("frappe.utils")
        utils.getdate = lambda x: date.fromisoformat(str(x)[:10])
        utils.now_datetime = lambda: datetime(2026, 11, 11, 12)
        utils.today = lambda: "2026-11-11"
        utils.get_system_timezone = lambda: "Asia/Dubai"
        access = types.ModuleType("rehab.charge_access")
        access.can = Mock(return_value=True)
        access.roles = lambda: {"clinical-manager"}
        access.fields = lambda dt, fields: list(fields)

        def fail(message, *args):
            raise Denied(message)

        access.fail = fail
        console = types.ModuleType("rehab.equipment_console")
        console.RESOURCE = "Rehab Resource"
        availability = types.ModuleType("rehab.equipment_availability")
        availability.plan_due = Mock(return_value="2026-11-12")
        screening = types.ModuleType("rehab.screening_api")
        screening.atomic = lambda fn: fn
        self.patch = patch.dict(
            sys.modules,
            {
                "rehab": package,
                "frappe": fake,
                "frappe.utils": utils,
                "rehab.charge_access": access,
                "rehab.equipment_console": console,
                "rehab.equipment_availability": availability,
                "rehab.screening_api": screening,
            },
        )
        self.patch.start()
        self.addCleanup(self.patch.stop)
        spec = importlib.util.spec_from_file_location(
            "inspection_policy", ROOT / "rehab/inspection_console.py"
        )
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)
        self.access = access
        self.availability = availability
        self.plan = Doc(owner="operator", assigned_to="operator", status="Active")

    def test_custom_native_role_can_manage(self):
        self.assertTrue(self.api.can_write(self.api.PLAN, self.plan))

    def test_owner_rule_is_enforced(self):
        self.perms[0].if_owner = 1
        self.plan.owner = "another"
        self.assertFalse(self.api.can_write(self.api.PLAN, self.plan))

    def test_disabled_or_automatic_roles_do_not_delegate(self):
        self.perms[0].role = "disabled-role"
        self.assertFalse(self.api.can_write(self.api.PLAN, self.plan))

    def test_inspector_needs_create_and_read(self):
        self.access.can.side_effect = lambda dt, right: right != "create"
        self.assertFalse(self.api.inspect_allowed(self.plan))

    def test_non_assignee_without_management_cannot_inspect(self):
        self.plan.assigned_to = "another"
        self.access.can.side_effect = lambda dt, right: right != "write"
        self.assertFalse(self.api.inspect_allowed(self.plan))

    def test_retired_plan_cannot_be_executed(self):
        self.plan.status = "Retired"
        self.assertFalse(self.api.inspect_allowed(self.plan))

    def test_due_plan_cannot_be_retired(self):
        for due in ["2026-11-10", "2026-11-11"]:
            self.availability.plan_due.return_value = due
            with self.assertRaises(Denied):
                self.api.retirement_guard(self.plan)

    def test_future_plan_can_be_retired(self):
        self.api.retirement_guard(self.plan)

    def test_checklist_digest_must_match(self):
        from rehab.equipment_rules import checklist
        from rehab.assessment_rules import digest
        import json

        schema = checklist([{"label": "Check identity"}])
        self.plan.update(schema_json=json.dumps(schema), schema_digest=digest(schema))
        self.assertEqual(self.api.plan_schema(self.plan), schema)
        self.plan.schema_json = json.dumps([{"label": "Changed"}])
        with self.assertRaises(Denied):
            self.api.plan_schema(self.plan)

    def test_action_context_does_not_escape_errors(self):
        with self.assertRaises(RuntimeError):
            with self.api.controlled("create", "previous"):
                self.assertTrue(self.api.in_console())
                self.assertEqual(self.api.supersedes(), "previous")
                raise RuntimeError()
        self.assertFalse(self.api.in_console())

    def test_masked_source_fields_block_execution(self):
        self.access.fields = lambda dt, names: []
        with self.assertRaises(Denied):
            self.api.required_fields(self.api.PLAN, ["schema_json"])


if __name__ == "__main__":
    unittest.main()
