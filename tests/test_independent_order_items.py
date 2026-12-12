"""Independent masters must not acquire implicit treatment execution mappings."""

import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]


class InvalidItem(Exception):
    pass


class Doc(dict):
    __getattr__ = dict.get

    def __setattr__(self, key, value):
        self[key] = value


class IndependentOrderItemTest(unittest.TestCase):
    def setUp(self):
        package = types.ModuleType("rehab")
        package.__path__ = [str(ROOT / "rehab")]
        frappe = types.ModuleType("frappe")
        frappe.whitelist = lambda **kwargs: lambda fn: fn
        frappe.PermissionError = InvalidItem
        frappe.flags = {}
        document = types.ModuleType("frappe.model.document")
        document.Document = object
        self.access = types.ModuleType("rehab.charge_access")
        self.access.text = lambda value, *args: value

        def integer(value, low, high):
            if not low <= int(value) <= high:
                raise InvalidItem("次数范围")
            return int(value)

        def fail(message, *args):
            raise InvalidItem(message)

        self.access.integer = integer
        self.access.fail = fail
        self.access.checked = Mock()
        self.access.checked.return_value = Doc(disabled=0, order_type="TYPE")
        self.mapping = types.ModuleType("rehab.therapy_catalog")
        self.mappings = set()
        def assert_mapping(order, therapy):
            if (order, therapy) not in self.mappings:
                fail("所选治疗项目未关联此医嘱项目。")
        self.mapping.assert_mapping = assert_mapping
        charges = types.ModuleType("rehab.order_item_charges")
        charges.validate = Mock()
        self.modules = patch.dict(
            sys.modules,
            {
                "rehab": package,
                "frappe": frappe,
                "frappe.model.document": document,
                "rehab.charge_access": self.access,
                "rehab.order_item_charges": charges,
                "rehab.therapy_catalog": self.mapping,
            },
        )
        self.modules.start()
        spec = importlib.util.spec_from_file_location(
            "independent_master", ROOT / "rehab/charge_order_item.py"
        )
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.doc = Doc(
            code="INDEPENDENT",
            order_type="TYPE",
            order_category="CATEGORY",
            item_name="Independent",
            default_sessions=1,
            order_term="",
            source_legacy_id=None,
            disabled=0,
            get_doc_before_save=lambda: None,
            is_new=lambda: True,
        )

    def tearDown(self):
        self.modules.stop()

    def test_master_validation_needs_no_treatment_link_or_treatment_read(self):
        self.module.RehabOrderItem.validate(self.doc)
        self.assertEqual(self.access.checked.call_args_list, [
            call("Rehab Order Type", "TYPE", lock=True),
            call("Rehab Order Category", "CATEGORY", lock=True),
        ])
        self.assertNotIn("therapy_type", self.module.FIELDS)

    def test_classification_required_even_without_therapy(self):
        self.doc.order_category = ""
        with self.assertRaisesRegex(InvalidItem, "医嘱类型和医嘱分类"):
            self.module.RehabOrderItem.validate(self.doc)

    def test_explicit_zero_default_sessions_is_rejected(self):
        self.doc.default_sessions = 0
        with self.assertRaises(InvalidItem):
            self.module.RehabOrderItem.validate(self.doc)

    def test_new_master_cannot_inject_an_archived_execution_mapping(self):
        self.doc.legacy_therapy_type = "ARBITRARY"
        with self.assertRaisesRegex(InvalidItem, "历史治疗关系"):
            self.module.RehabOrderItem.validate(self.doc)

    def test_basic_selection_is_independent_of_treatment(self):
        self.access.checked.return_value = self.doc
        self.assertIs(self.module.validate_selection("INDEPENDENT", "OTHER-TREATMENT"), self.doc)
        self.access.checked.assert_called_once_with("Rehab Order Item", "INDEPENDENT")

    def test_unmapped_master_cannot_enter_the_legacy_execution_flow(self):
        self.access.checked.return_value = self.doc
        with self.assertRaisesRegex(InvalidItem, "未关联"):
            self.module.validate_legacy_selection("INDEPENDENT", "ARBITRARY")

    def test_execution_uses_treatment_owned_mapping_instead_of_archived_field(self):
        self.doc.legacy_therapy_type = "OLD-TREATMENT"
        self.access.checked.return_value = self.doc
        self.doc.name = "INDEPENDENT"
        self.mappings.add(("INDEPENDENT", "NEW-TREATMENT"))
        self.assertIs(
            self.module.validate_legacy_selection("INDEPENDENT", "NEW-TREATMENT"), self.doc
        )
        with self.assertRaisesRegex(InvalidItem, "未关联"):
            self.module.validate_legacy_selection("INDEPENDENT", "OLD-TREATMENT")

    def test_active_schema_removes_treatment_and_protects_historical_identifier(self):
        source = json.loads(
            (ROOT / "rehab/rehab/doctype/rehab_order_item/rehab_order_item.json").read_text(
                encoding="utf-8"
            )
        )
        fields = {row["fieldname"]: row for row in source["fields"]}
        self.assertNotIn("therapy_type", fields)
        archived = fields["legacy_therapy_type"]
        self.assertEqual(archived["fieldtype"], "Data")
        self.assertTrue(all(archived[key] for key in ("hidden", "read_only", "no_copy")))


if __name__ == "__main__":
    unittest.main()
