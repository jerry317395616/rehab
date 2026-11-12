"""Whole-session staffing, alternative/all-device requirements and bounded input."""

import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "resource_rules", Path(__file__).resolve().parents[1] / "rehab/therapy_resource_rules.py"
)
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)


class ResourceRulesTest(unittest.TestCase):
    def rules(self, **values):
        return R.requirements(
            dict(
                rehab_requires_therapist=1,
                rehab_requires_equipment=1,
                rehab_therapist_count=2,
                rehab_equipment_types=[
                    dict(equipment_type="A", quantity=2),
                    dict(equipment_type="B", quantity=1),
                ],
                **values,
            )
        )

    def test_alternative_types_require_exact_quantity(self):
        r = self.rules()
        R.selection(r, "main", ["helper"], ["d1", "d2"], {"d1": "A", "d2": "A"}, "Advance")
        R.selection(r, "main", ["helper"], ["d3"], {"d3": "B"}, "Advance")
        with self.assertRaisesRegex(ValueError, "类型或数量"):
            R.selection(r, "main", ["helper"], ["d1"], {"d1": "A"}, "Advance")

    def test_all_types_are_joint_requirements(self):
        r = self.rules(rehab_equipment_mode="All")
        R.selection(
            r, "main", ["helper"], ["d1", "d2", "d3"], {"d1": "A", "d2": "A", "d3": "B"}, "Advance"
        )
        with self.assertRaises(ValueError):
            R.selection(r, "main", ["helper"], ["d1", "d2"], {"d1": "A", "d2": "A"}, "Advance")

    def test_single_task_needs_every_required_person(self):
        r = self.rules()
        with self.assertRaisesRegex(ValueError, "2 名"):
            R.selection(r, "main", [], ["d3"], {"d3": "B"}, "Advance")
        with self.assertRaisesRegex(ValueError, "主治疗师"):
            R.selection(r, "main", ["main"], ["d3"], {"d3": "B"}, "Advance")

    def test_onsite_requires_explicit_project_permission(self):
        r = self.rules()
        with self.assertRaisesRegex(ValueError, "提前预约"):
            R.selection(r, "main", ["helper"], ["d3"], {"d3": "B"}, "Onsite")
        r["booking_required"] = False
        R.selection(r, "main", ["helper"], ["d3"], {"d3": "B"}, "Onsite")

    def test_resource_only_task_retains_an_owner_without_staff_reservation(self):
        r = R.requirements(dict(rehab_requires_therapist=0, rehab_requires_equipment=0))
        R.selection(r, "owner", [], [], {}, "Advance")
        self.assertEqual(r["therapist_count"], 0)
        with self.assertRaises(ValueError):
            R.selection(r, "owner", ["helper"], [], {}, "Advance")

    def test_optional_equipment_still_obeys_quantity_rules(self):
        r = R.requirements(dict(rehab_requires_therapist=0, rehab_requires_equipment=0))
        R.selection(r, "owner", [], ["device"], {}, "Advance")
        with self.assertRaises(ValueError):
            R.selection(r, "owner", [], ["device", "extra"], {}, "Advance")

    def test_required_count_and_preparation_time_bounds(self):
        for bad in (0, -1, 51, 1.5, True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                R.requirements(dict(rehab_requires_therapist=1, rehab_therapist_count=bad))
        for bad in (-1, 241, "1.5"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.rules(rehab_equipment_buffer=bad)
        self.assertEqual(self.rules(rehab_equipment_buffer=5)["equipment_buffer"], 5)

    def test_unknown_modes_and_oversized_combination_rejected(self):
        with self.assertRaises(ValueError):
            self.rules(rehab_equipment_mode="Parallel")
        with self.assertRaises(ValueError):
            R.requirements(
                dict(
                    rehab_requires_equipment=1, rehab_equipment_mode="All", rehab_equipment_types=[]
                )
            )
        with self.assertRaises(ValueError):
            R.requirements(
                dict(
                    rehab_requires_equipment=1,
                    rehab_equipment_mode="All",
                    rehab_equipment_types=[
                        dict(equipment_type="A", quantity=6),
                        dict(equipment_type="B", quantity=5),
                    ],
                )
            )

    def test_identifier_lists_are_distinct_bounded_and_deterministic(self):
        self.assertEqual(R.identifiers('["b","a"]', "人员"), ["a", "b"])
        for bad in (["a", "a"], {"name": "a"}, [""], [1], "broken", [str(i) for i in range(51)]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                R.identifiers(bad, "人员")


if __name__ == "__main__":
    unittest.main()
