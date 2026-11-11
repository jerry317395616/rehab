"""Snapshot compatibility and immutability without a Frappe database."""

import copy
import importlib
import json
from decimal import Decimal
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class InvalidSnapshot(Exception):
    pass


class Doc(dict):
    __getattr__ = dict.get

    def __setattr__(self, key, value):
        self[key] = value

    def set(self, field, rows):
        self[field] = [Doc(row) for row in rows]


class DirectChargeBindingTest(unittest.TestCase):
    def setUp(self):
        package = types.ModuleType("rehab")
        package.__path__ = [str(Path(__file__).resolve().parents[1] / "rehab")]
        frappe = types.ModuleType("frappe")
        frappe.whitelist = lambda **kwargs: lambda fn: fn
        frappe.PermissionError = InvalidSnapshot
        access = types.ModuleType("rehab.charge_access")
        access.number = lambda value, positive=False: Decimal(str(value))

        def fail(message, kind=None):
            raise InvalidSnapshot(message)

        access.fail = fail
        utils = types.ModuleType("frappe.utils")
        utils.today = lambda: "2026-11-11"
        document = types.ModuleType("frappe.model.document")
        document.Document = object
        catalog = types.ModuleType("rehab.charge_catalog_api")
        catalog.item = catalog.mark_managed = lambda *args: None
        prices = types.ModuleType("rehab.charge_price_api")
        prices.day = lambda value: value
        self.modules = patch.dict(
            sys.modules,
            {
                "rehab": package,
                "frappe": frappe,
                "frappe.utils": utils,
                "frappe.model.document": document,
                "rehab.charge_access": access,
                "rehab.charge_catalog_api": catalog,
                "rehab.charge_price_api": prices,
            },
        )
        self.modules.start()
        for name in ("rehab.charge_binding", "rehab.order_item_charges", "rehab.charge_scheme"):
            sys.modules.pop(name, None)
        self.binding = importlib.import_module("rehab.charge_binding")
        self.digest = importlib.import_module("rehab.charge_scheme").digest
        self.project = Doc(
            name="ORDER-ITEM",
            therapy_type="THERAPY",
            modified="revision-1",
            charge_items=[
                Doc(
                    line_key="stable-key",
                    item_code="SERVICE",
                    uom="Session",
                    default_qty=2,
                    quantity_mode="Fixed",
                    requirement="Required",
                    enabled=1,
                )
            ],
        )
        self.order = Doc(
            name="ORDER",
            patient="PATIENT",
            company="COMPANY",
            therapy_type="THERAPY",
            rehab_order_item="ORDER-ITEM",
        )
        self.binding.freeze_direct(self.order, self.project)

    def tearDown(self):
        self.modules.stop()

    def test_direct_snapshot_is_independent_of_future_catalogue_edits(self):
        self.project.charge_items.clear()
        self.assertEqual(self.binding.mapped_lines(self.order)[0]["default_qty"], "2")
        self.assertFalse(self.order.rehab_charge_scheme)

    def test_freeze_uses_the_actual_order_without_a_master_treatment_field(self):
        self.project.pop("therapy_type")
        self.binding.freeze_direct(self.order, self.project)
        self.assertEqual(self.binding.snapshot(self.order)["definition"]["therapy_type"], "THERAPY")

    def test_frozen_typed_rows_cannot_be_changed(self):
        self.order.rehab_charge_items[0].default_qty = 3
        with self.assertRaisesRegex(InvalidSnapshot, "冻结明细"):
            self.binding.snapshot(self.order)

    def test_submitted_order_hook_rejects_row_injection(self):
        old = Doc(self.order, status="Approved")
        self.order.get_doc_before_save = lambda: old
        self.order.set("rehab_charge_items", [])
        with self.assertRaisesRegex(InvalidSnapshot, "提交流程"):
            self.binding.validate_order(self.order)

    def test_submitted_order_hook_rejects_child_name_replacement(self):
        old = copy.deepcopy(self.order)
        old.status = "Approved"
        self.order.get_doc_before_save = lambda: old
        self.order.rehab_charge_items[0].name = "another-orders-child"
        with self.assertRaisesRegex(InvalidSnapshot, "提交流程"):
            self.binding.validate_order(self.order)

    def test_json_tampering_fails_digest_validation(self):
        value = json.loads(self.order.rehab_charge_snapshot)
        value["definition"]["lines"][0]["item_code"] = "OTHER"
        self.order.rehab_charge_snapshot = json.dumps(value)
        with self.assertRaisesRegex(InvalidSnapshot, "摘要"):
            self.binding.snapshot(self.order)

    def test_re_signed_snapshot_cannot_move_between_patients(self):
        value = json.loads(self.order.rehab_charge_snapshot)
        value["patient"] = "OTHER"
        self.order.rehab_charge_snapshot = json.dumps(value)
        self.order.rehab_charge_digest = self.digest(value)
        with self.assertRaisesRegex(InvalidSnapshot, "实际医嘱来源"):
            self.binding.snapshot(self.order)

    def test_empty_direct_mapping_does_not_fall_back_to_single_charge(self):
        self.project.charge_items.clear()
        self.binding.freeze_direct(self.order, self.project)
        self.assertEqual(self.binding.mapped_lines(self.order), [])
        self.assertIsNone(self.binding.mapped_lines(Doc()))

    def test_legacy_scheme_snapshot_remains_readable_without_typed_rows(self):
        value = json.loads(self.order.rehab_charge_snapshot)
        value.update(schema="rehab-multi-charge-v1", scheme="OLD-SCHEME")
        self.order.rehab_charge_scheme = "OLD-SCHEME"
        self.order.rehab_charge_items = []
        self.order.rehab_charge_snapshot = json.dumps(value)
        self.order.rehab_charge_digest = self.digest(value)
        self.assertEqual(len(self.binding.mapped_lines(self.order)), 1)


if __name__ == "__main__":
    unittest.main()
