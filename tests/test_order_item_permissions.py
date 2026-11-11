"""Narrow, repeatable repairs for the non-submittable order-item catalogue."""

import copy
import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
TARGET = "Rehab Order Item"


class OrderItemPermissionsTest(unittest.TestCase):
    def setUp(self):
        self.rows = {
            "DocPerm": [
                dict(
                    name="standard",
                    parent=TARGET,
                    role="Rehab Manager",
                    submit=1,
                    read=1,
                    write=1,
                    create=1,
                    delete=1,
                    if_owner=0,
                    permlevel=0,
                ),
                dict(name="unrelated", parent="Rehab Charge Scheme", submit=1, read=1),
            ],
            "Custom DocPerm": [
                dict(
                    name="custom",
                    parent=TARGET,
                    role="Site role",
                    submit=1,
                    read=1,
                    write=0,
                    create=0,
                    delete=0,
                    if_owner=1,
                    permlevel=0,
                ),
                dict(
                    name="valid",
                    parent=TARGET,
                    role="Existing read-only role",
                    submit=0,
                    read=1,
                    write=0,
                    create=0,
                    delete=0,
                    if_owner=0,
                    permlevel=0,
                ),
                dict(name="unrelated-custom", parent="Rehab Order", submit=1, read=1),
            ],
        }
        self.frappe = types.ModuleType("frappe")
        self.frappe.db = types.SimpleNamespace(
            exists=Mock(return_value=True),
            get_value=Mock(return_value=0),
            set_value=Mock(side_effect=self.set_value),
        )
        self.query = Mock(side_effect=self.get_query)
        self.frappe.qb = types.SimpleNamespace(get_query=self.query)
        custom = types.ModuleType("frappe.core.doctype.custom_docperm.custom_docperm")
        self.native_update = custom.update_custom_docperm = Mock(side_effect=self.update_custom)
        native = types.ModuleType("frappe.core.doctype.doctype.doctype")
        self.clear_cache = native.clear_permissions_cache = Mock()
        self.modules = patch.dict(
            sys.modules,
            {
                "frappe": self.frappe,
                custom.__name__: custom,
                native.__name__: native,
            },
        )
        self.modules.start()
        spec = importlib.util.spec_from_file_location(
            "permission_repair", ROOT / "rehab/charge_install.py"
        )
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def tearDown(self):
        self.modules.stop()

    def get_query(self, kind, *, filters, fields, order_by, for_update, ignore_permissions):
        self.assertEqual(fields, ["name"])
        self.assertTrue(for_update)
        self.assertTrue(ignore_permissions)
        rows = [
            types.SimpleNamespace(name=row["name"])
            for row in self.rows[kind]
            if all(row.get(key) == value for key, value in filters.items())
        ]
        return types.SimpleNamespace(run=lambda as_dict: rows)

    def set_value(self, kind, name, field, value, **kwargs):
        next(row for row in self.rows[kind] if row["name"] == name)[field] = value

    def update_custom(self, name, values):
        self.assertEqual(values, {"submit": 0})
        self.set_value("Custom DocPerm", name, "submit", values["submit"])

    def test_only_invalid_submit_bits_change_and_custom_rules_use_native_hooks(self):
        before = copy.deepcopy(self.rows)
        changed = self.module.repair_order_item_permissions()
        self.assertEqual(
            changed,
            [
                {"doctype": "DocPerm", "name": "standard"},
                {"doctype": "Custom DocPerm", "name": "custom"},
            ],
        )
        expected = copy.deepcopy(before)
        expected["DocPerm"][0]["submit"] = 0
        expected["Custom DocPerm"][0]["submit"] = 0
        self.assertEqual(self.rows, expected)
        self.native_update.assert_called_once_with("custom", {"submit": 0})
        self.clear_cache.assert_called_once_with(TARGET)

    def test_repeated_installation_does_not_rewrite_permissions(self):
        self.module.repair_order_item_permissions()
        before = copy.deepcopy(self.rows)
        self.native_update.reset_mock()
        self.clear_cache.reset_mock()
        self.assertEqual(self.module.repair_order_item_permissions(), [])
        self.assertEqual(self.rows, before)
        self.native_update.assert_not_called()
        self.clear_cache.assert_not_called()

    def test_missing_catalogue_before_schema_install_is_a_noop(self):
        self.frappe.db.exists.return_value = False
        self.assertEqual(self.module.repair_order_item_permissions(), [])
        self.query.assert_not_called()

    def test_future_submittable_type_retains_valid_submit_grants(self):
        self.frappe.db.get_value.return_value = 1
        before = copy.deepcopy(self.rows)
        self.assertEqual(self.module.repair_order_item_permissions(), [])
        self.assertEqual(self.rows, before)
        self.query.assert_not_called()

    def test_custom_save_failure_propagates_to_the_migration_transaction(self):
        self.native_update.side_effect = RuntimeError("native save failed")
        with self.assertRaisesRegex(RuntimeError, "native save failed"):
            self.module.repair_order_item_permissions()
        self.clear_cache.assert_not_called()

    def test_shipped_catalogue_has_no_submission_lifecycle_rights(self):
        source = json.loads(
            (ROOT / "rehab/rehab/doctype/rehab_order_item/rehab_order_item.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertFalse(source.get("is_submittable"))
        self.assertTrue(source["permissions"])
        for row in source["permissions"]:
            for right in ("submit", "cancel", "amend"):
                self.assertFalse(row.get(right), (row["role"], right))


if __name__ == "__main__":
    unittest.main()
