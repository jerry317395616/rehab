"""Execution catalogue invariants and preservation of pending clinical work."""

import importlib.util
from datetime import datetime
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch


class Invalid(Exception):
    pass


class Doc(dict):
    __getattr__ = dict.get

    def __setattr__(self, key, value):
        self[key] = value

    def set(self, key, value):
        self[key] = value


class TherapyCatalogTest(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        package = types.ModuleType("rehab")
        package.__path__ = [str(root / "rehab")]
        fake = self.frappe = types.ModuleType("frappe")
        fake.whitelist = lambda **kw: lambda fn: fn
        fake.PermissionError = Invalid
        fake.db = types.SimpleNamespace(
            exists=Mock(return_value=False), get_value=Mock(return_value=0)
        )
        fake.get_doc = Mock()
        fake.qb = types.SimpleNamespace(get_query=Mock())
        self.query = fake.qb.get_query.return_value
        self.query.run.return_value = []
        utils = types.ModuleType("frappe.utils")
        utils.cint = lambda value: int(value or 0)
        access = self.access = types.ModuleType("rehab.charge_access")

        def fail(message, *args):
            raise Invalid(message)

        def integer(value, low, high):
            if not low <= int(value) <= high:
                fail("整数范围无效")
            return int(value)

        access.fail = fail
        access.text = lambda value, *args, **kwargs: value or ""
        access.integer = integer
        access.switch = lambda value: int(value)
        access.can = Mock(return_value=True)
        access.validate_link = Mock()
        availability = types.ModuleType("rehab.project_availability")
        availability.require_active = Mock()
        self.modules = patch.dict(
            sys.modules,
            {
                "rehab": package,
                "frappe": fake,
                "frappe.utils": utils,
                "rehab.charge_access": access,
                "rehab.project_availability": availability,
            },
        )
        self.modules.start()
        spec = importlib.util.spec_from_file_location(
            "therapy_under_test", root / "rehab/therapy_catalog.py"
        )
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.module.check_source = Mock()
        self.old = Doc(
            name="TX-1",
            rehab_treatment_code="TX-1",
            rehab_display_label="Treatment",
            therapy_type="Original stable identity",
            default_duration=30,
            rehab_category="",
            rehab_short_name="",
            rehab_search_code="T",
            rehab_project_kind="Treatment",
            rehab_allow_outpatient=1,
            rehab_allow_inpatient=1,
            rehab_allow_bedside=1,
            rehab_properties_ready=1,
            rehab_gap_minutes=0,
            rehab_requires_therapist=1,
            rehab_requires_equipment=0,
            rehab_catalog_ready=1,
            rehab_departments=[],
            rehab_order_items=[],
            rehab_equipment_types=[],
        )
        self.doc = Doc(self.old, get_doc_before_save=lambda: self.old)

    def tearDown(self):
        self.modules.stop()

    def test_pending_tasks_prevent_execution_rule_changes(self):
        self.doc.rehab_gap_minutes = 15
        self.frappe.db.exists.side_effect = lambda dt, *args: dt == "Rehab Treatment Task"
        with self.assertRaisesRegex(Invalid, "待执行任务"):
            self.module.validate(self.doc)

    def test_pending_tasks_allow_new_duration_for_future_prescriptions(self):
        self.doc.default_duration = 45
        self.frappe.db.exists.side_effect = lambda dt, *args: dt == "Rehab Treatment Task"
        self.module.validate(self.doc)
        self.assertEqual(self.doc.default_duration, 45)

    def test_declarative_flags_do_not_change_active_task_policy(self):
        self.doc.rehab_fixed_time_booking = 1
        self.doc.rehab_multi_booking = 1
        self.doc.rehab_batch_booking = 1
        self.frappe.db.exists.side_effect = lambda dt, *args: dt == "Rehab Treatment Task"
        self.module.validate(self.doc)
        self.assertNotIn("rehab_fixed_slots_only", self.doc)
        self.assertNotIn("rehab_group_enabled", self.doc)
        self.assertNotIn("rehab_fixed_slots", self.doc)

    def test_definition_output_does_not_leak_unreadable_attributes(self):
        result = self.module.D.output(
            dict(rehab_display_label="Treatment", rehab_booking_limit=3),
            ["rehab_display_label"],
        )
        self.assertEqual(result["schema_version"], 1)
        self.assertEqual(result["attributes"], {"rehab_display_label": "Treatment"})

    def test_display_name_can_change_without_rewriting_native_identity(self):
        self.doc.rehab_display_label = "New display label"
        self.frappe.db.exists.return_value = True
        self.module.validate(self.doc)
        self.assertEqual(self.doc.therapy_type, "Original stable identity")

    def test_live_orders_prevent_mapping_removal(self):
        self.old.rehab_order_items = [Doc(order_item="ORDER-A")]
        self.frappe.db.exists.side_effect = lambda dt, *args: dt == "Rehab Order"
        with self.assertRaisesRegex(Invalid, "有效医嘱"):
            self.module.validate(self.doc)

    def test_duplicate_order_mapping_is_rejected(self):
        self.doc.rehab_order_items = [Doc(order_item="ORDER-A"), Doc(order_item="ORDER-A")]
        with self.assertRaisesRegex(Invalid, "重复行"):
            self.module.validate(self.doc)

    def test_multiple_default_departments_are_rejected(self):
        self.doc.rehab_departments = [
            Doc(company="", department="A", is_default=1),
            Doc(company="", department="B", is_default=1),
        ]
        with self.assertRaisesRegex(Invalid, "一项默认"):
            self.module.validate(self.doc)

    def test_required_equipment_and_execution_department_are_enforced(self):
        self.doc.rehab_requires_equipment = 1
        self.doc.rehab_departments = [Doc(company="HOSPITAL-A", department="DEPT-A")]
        self.frappe.get_doc.return_value = self.doc
        order = Doc(
            therapy_type="TX-1",
            company="HOSPITAL-A",
            clinical_department="DEPT-A",
            patient="PATIENT",
        )
        start, end = datetime(2026, 11, 12, 10), datetime(2026, 11, 12, 10, 30)
        with self.assertRaisesRegex(Invalid, "要求设备"):
            self.module.assert_execution(order, None, start, end)
        order.company = "HOSPITAL-B"
        with self.assertRaisesRegex(Invalid, "本机构"):
            self.module.assert_execution(order, "DEVICE", start, end)

    def test_gap_conflicts_reject_booking_and_use_current_locked_read(self):
        self.doc.rehab_gap_minutes = 10
        self.frappe.get_doc.return_value = self.doc
        self.query.run.return_value = [Doc(name="OTHER-TASK")]
        order = Doc(therapy_type="TX-1", patient="PATIENT")
        with self.assertRaisesRegex(Invalid, "间隔不足"):
            self.module.assert_execution(
                order,
                None,
                datetime(2026, 11, 12, 10),
                datetime(2026, 11, 12, 10, 30),
                "CURRENT-TASK",
                True,
            )
        args = self.frappe.qb.get_query.call_args.kwargs
        self.assertTrue(args["for_update"])
        self.assertEqual(args["filters"]["name"], ["not in", ["CURRENT-TASK"]])
        self.assertEqual(args["filters"]["patient"], "PATIENT")

    def test_independent_catalogue_skips_native_billing_side_effects(self):
        effects = []

        class Native(Doc):
            def after_insert(self):
                effects.append("Item and Item Price")

        class Extended(self.module.TherapyCatalogMixin, Native):
            pass

        Extended(rehab_independent_catalog=1).after_insert()
        self.assertEqual(effects, [])
        Extended(rehab_independent_catalog=0).after_insert()
        self.assertEqual(effects, ["Item and Item Price"])

    def test_chinese_search_code_is_generated_and_tracks_automatic_name_changes(self):
        self.doc.rehab_display_label = "言语训练"
        self.module.P.validate(self.doc, self.old)
        self.assertEqual(self.doc.rehab_search_code, "YYXL")

    def test_manual_search_code_is_preserved_when_name_changes(self):
        self.old.rehab_search_code = self.doc.rehab_search_code = "CUSTOM"
        self.doc.rehab_display_label = "言语训练"
        self.module.P.validate(self.doc, self.old)
        self.assertEqual(self.doc.rehab_search_code, "CUSTOM")

    def test_mixed_latin_and_chinese_keeps_the_first_chinese_initial(self):
        self.assertEqual(self.module.P.search_code("PT言语训练"), "PYYXL")

    def test_assessment_requires_real_template_when_selected(self):
        self.doc.rehab_project_kind = "Assessment"
        with self.assertRaisesRegex(Invalid, "须选择评估模板"):
            self.module.P.validate(self.doc, self.old)

    def test_template_selection_cannot_bypass_source_permissions(self):
        self.doc.rehab_project_kind = "Assessment"
        self.doc.rehab_assessment_template = "OTHER-TEMPLATE"
        self.access.can.return_value = False
        with self.assertRaisesRegex(Invalid, "读取、选择权限"):
            self.module.P.validate(self.doc, self.old)

    def test_disabled_category_cannot_be_newly_selected(self):
        self.doc.rehab_category_ref = "CATEGORY"
        self.frappe.db.get_value.return_value = Doc(category_name="言语治疗", disabled=1)
        with self.assertRaisesRegex(Invalid, "启用的治疗分类"):
            self.module.P.validate(self.doc, self.old)

    def test_no_applicable_scene_is_rejected(self):
        for field in self.module.P.CARE.values():
            self.doc[field] = 0
        with self.assertRaisesRegex(Invalid, "至少选择一种"):
            self.module.P.validate(self.doc, self.old)

    def test_scene_restriction_is_enforced_for_execution(self):
        self.doc.rehab_allow_outpatient = 0
        self.frappe.get_doc.return_value = self.doc
        with self.assertRaisesRegex(Invalid, "不适用于"):
            self.module.P.assert_care_setting(self.doc.name, "Outpatient", True)

    def test_treatment_cannot_retain_an_assessment_only_template(self):
        self.doc.rehab_assessment_template = "TEMPLATE"
        with self.assertRaisesRegex(Invalid, "只有评估项目"):
            self.module.P.validate(self.doc, self.old)

    def test_clearing_category_link_clears_the_compatibility_label(self):
        self.old.rehab_category_ref = "CATEGORY"
        self.old.rehab_category = self.doc.rehab_category = "Old category"
        self.doc.rehab_category_ref = ""
        self.module.P.validate(self.doc, self.old)
        self.assertEqual(self.doc.rehab_category, "")
        self.assertIsNone(self.doc.rehab_category_ref)


if __name__ == "__main__":
    unittest.main()
