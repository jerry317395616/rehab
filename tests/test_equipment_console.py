"""Device identity and lifecycle gates also apply to generic document writes."""

import importlib.util
from contextvars import ContextVar
from datetime import datetime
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

    def __setattr__(self, key, value):
        self[key] = value

    def set(self, key, value):
        self[key] = value

    def is_new(self):
        return self.get("_new", False)


class EquipmentGateTest(unittest.TestCase):
    def setUp(self):
        package = types.ModuleType("rehab")
        package.__path__ = [str(ROOT / "rehab")]
        fake = types.ModuleType("frappe")
        fake.whitelist = lambda **kwargs: lambda f: f
        fake.PermissionError = fake.ValidationError = Denied
        self.db = fake.db = types.SimpleNamespace(
            exists=Mock(return_value=False),
            get_value=Mock(return_value=0),
            sql=Mock(return_value=()),
        )
        utils = types.ModuleType("frappe.utils")
        utils.now_datetime = datetime.now
        access = types.ModuleType("rehab.charge_access")
        access.require = Mock()
        access.text = lambda value, *args, **kwargs: (value or "").strip()

        def fail(message, *args):
            raise Denied(message)

        access.fail = fail
        store = types.ModuleType("rehab.operations_v13_store")
        store.RECORD = "Rehab Operations Workspace"
        store._writing = ContextVar("test_writing", default=False)
        self.modules = patch.dict(
            sys.modules,
            {
                "rehab": package,
                "frappe": fake,
                "frappe.utils": utils,
                "rehab.charge_access": access,
                "rehab.operations_v13_store": store,
            },
        )
        self.modules.start()
        self.addCleanup(self.modules.stop)
        spec = importlib.util.spec_from_file_location(
            "equipment_gate_test", ROOT / "rehab/equipment_console.py"
        )
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)
        self.api.used = Mock(return_value=False)
        self.access = access
        self.doc = Doc(
            name="resource-1",
            resource_type="Equipment",
            resource_name="Unit 1",
            display_label="EQ-1",
            enabled=0,
            company="Company A",
            department="Medical A",
            equipment_serial="SN-1",
        )
        self.old = Doc(self.doc)

    def test_authorization_precedes_identity_claims(self):
        self.access.require.side_effect = Denied("no permission")
        with self.assertRaises(Denied):
            self.api.validate_device(self.doc, self.old)
        self.db.sql.assert_not_called()

    def test_room_conversion_is_rejected(self):
        self.doc.resource_type = "Room"
        with self.assertRaises(Denied):
            self.api.validate_device(self.doc, self.old)

    def test_new_equipment_cannot_start_enabled(self):
        self.doc._new = True
        self.doc.enabled = 1
        with self.assertRaisesRegex(Denied, "待启用"):
            self.api.validate_device(self.doc, None)

    def test_direct_enable_and_disable_are_rejected(self):
        for old, new in [(0, 1), (1, 0)]:
            self.old.enabled = old
            self.doc.enabled = new
            with self.assertRaisesRegex(Denied, "受控"):
                self.api.validate_device(self.doc, self.old)

    def test_controlled_state_context_is_scoped(self):
        self.doc.enabled = 1
        with self.api.transition("activate"):
            self.api.validate_device(self.doc, self.old)
        self.assertIsNone(self.api._transition.get())
        with self.assertRaises(Denied):
            self.api.validate_device(self.doc, self.old)

    def test_accepted_inspection_is_not_generic_input(self):
        self.doc.equipment_accepted_inspection = "inspection-1"
        with self.assertRaisesRegex(Denied, "验收来源"):
            self.api.validate_device(self.doc, self.old)

    def test_code_is_immutable_and_casefold_claims_are_shared(self):
        from rehab.assessment_rules import digest

        self.api.validate_device(self.doc, self.old)
        self.assertEqual(self.doc.equipment_code_key, digest("eq-1"))
        self.assertEqual(self.doc.equipment_serial_key, digest("sn-1"))
        self.assertTrue(any("lock in share mode" in c.args[0] for c in self.db.sql.call_args_list))
        self.doc.display_label = "EQ-2"
        with self.assertRaisesRegex(Denied, "编号创建后"):
            self.api.validate_device(self.doc, self.old)

    def test_duplicates_do_not_disclose_other_records(self):
        self.db.sql.return_value = (("private-resource",),)
        with self.assertRaisesRegex(Denied, "已被登记") as error:
            self.api.validate_device(self.doc, self.old)
        self.assertNotIn("private-resource", str(error.exception))

    def test_identity_is_frozen_by_asset_or_history(self):
        for asset, used in [("asset-1", False), (None, True)]:
            self.old.asset = asset
            self.doc.asset = asset
            self.api.used.return_value = used
            self.doc.equipment_serial = "SN-2"
            with self.assertRaisesRegex(Denied, "物理身份"):
                self.api.validate_device(self.doc, self.old)

    def test_company_and_department_frozen_for_linked_devices(self):
        self.old.asset = self.doc.asset = "asset-1"
        self.doc.company = "Company B"
        with self.assertRaisesRegex(Denied, "机构"):
            self.api.validate_device(self.doc, self.old)

    def test_draft_identity_can_be_corrected(self):
        self.doc.equipment_serial = "SN-2"
        self.api.validate_device(self.doc, self.old)
        self.assertTrue(self.doc.equipment_serial_key)


if __name__ == "__main__":
    unittest.main()
