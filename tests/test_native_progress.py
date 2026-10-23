"""The adapter's permission boundary and parent restrictions, without a live site.

The fake get_list models an already permission-filtered result. Real Frappe User
Permission SQL is covered by isolated-site integration checks, not this fake.
"""

from collections import Counter
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class ValidationError(Exception):
    pass


class PermissionDenied(Exception):
    pass


class NativeProgressTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.patient_checks = []
        self.patient_allowed = True
        self.sessions = [
            {"name": "visible", "patient": "P1", "docstatus": 1, "therapy_type": "PT", "visible": True},
            {"name": "hidden", "patient": "P1", "docstatus": 1, "therapy_type": "OT", "visible": False},
            {"name": "other-patient", "patient": "P2", "docstatus": 1, "therapy_type": "OT", "visible": True},
            {"name": "draft", "patient": "P1", "docstatus": 0, "therapy_type": "PT", "visible": True},
            {"name": "cancelled", "patient": "P1", "docstatus": 2, "therapy_type": "PT", "visible": True},
        ]
        self.exercises = []
        fake = types.ModuleType("frappe")
        fake.ValidationError = ValidationError
        fake.PermissionError = PermissionDenied
        fake.whitelist = lambda **kwargs: lambda method: method
        fake.get_list = self.get_list
        fake.get_doc = self.get_doc

        def throw(message, exception):
            raise exception(message)

        fake.throw = throw
        fake.get_all = lambda *args, **kwargs: self.fail("The adapter must retain query permissions")
        path = Path(__file__).parents[1] / "rehab" / "compat" / "patient_progress.py"
        spec = importlib.util.spec_from_file_location("_native_progress_under_test", path)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"frappe": fake}):
            spec.loader.exec_module(module)
        self.distribution = module.get_therapy_sessions_distribution_data

    def get_doc(self, doctype, name):
        self.assertEqual(doctype, "Patient")

        def check_permission(action):
            self.patient_checks.append((name, action))
            if not self.patient_allowed:
                raise PermissionDenied("Patient denied")

        return types.SimpleNamespace(check_permission=check_permission)

    @staticmethod
    def matches(row, filters):
        for field, wanted in filters.items():
            value = row.get(field)
            if isinstance(wanted, list):
                if wanted[0] != "in" or value not in wanted[1]:
                    return False
            elif value != wanted:
                return False
        return True

    def get_list(self, doctype, **kwargs):
        self.calls.append((doctype, kwargs))
        self.assertFalse(kwargs.get("ignore_permissions"))
        self.assertFalse(kwargs.get("ignore_user_permissions"))
        self.assertEqual(kwargs.get("limit_page_length"), 0)
        if doctype == "Therapy Session":
            source = [row for row in self.sessions if row["visible"]]
        elif doctype == "Exercise":
            self.assertEqual(kwargs.get("parent_doctype"), "Therapy Session")
            source = self.exercises
        else:
            self.fail("Unexpected query")
        rows = [row for row in source if self.matches(row, kwargs["filters"])]
        if kwargs.get("pluck"):
            return [row[kwargs["pluck"]] for row in rows]
        field = kwargs["group_by"]
        self.assertEqual(kwargs["fields"], [field, {"COUNT": "*", "as": "total"}])
        return [{field: value, "total": total} for value, total in Counter(row[field] for row in rows).items()]

    def test_patient_read_is_checked_before_queries(self):
        self.patient_allowed = False
        for field in ("therapy_type", "exercise_type"):
            with self.subTest(field=field), self.assertRaises(PermissionDenied):
                self.distribution("P1", field)
        self.assertEqual(self.patient_checks, [("P1", "read"), ("P1", "read")])
        self.assertEqual(self.calls, [])

    def test_invalid_field_and_patient_never_reach_query(self):
        for field in ("patient", "name", "count(*)", "therapy_type desc", None, ["therapy_type"]):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                self.distribution("P1", field)
        for patient in (None, "", " ", {"name": "P1"}):
            with self.subTest(patient=patient), self.assertRaises(ValidationError):
                self.distribution(patient, "therapy_type")
        self.assertEqual(self.patient_checks, [])
        self.assertEqual(self.calls, [])

    def test_therapy_counts_only_visible_submitted_sessions_for_patient(self):
        self.assertEqual(self.distribution("P1", "therapy_type"), {
            "labels": ["PT"], "datasets": [{"values": [1]}],
        })
        self.assertEqual(self.patient_checks, [("P1", "read")])

    def test_exercises_are_bounded_to_visible_submitted_parent_and_correct_table(self):
        valid = {"parent": "visible", "parenttype": "Therapy Session", "parentfield": "exercises", "docstatus": 1, "exercise_type": "Walking"}
        self.exercises = [valid, dict(valid)]
        for overrides in (
            {"parent": "hidden"}, {"parent": "other-patient"}, {"parent": "draft"},
            {"parent": "cancelled"}, {"parenttype": "Therapy Plan"},
            {"parentfield": "other_exercises"}, {"docstatus": 0}, {"docstatus": 2},
        ):
            self.exercises.append({**valid, **overrides, "exercise_type": "Excluded"})
        self.assertEqual(self.distribution("P1", "exercise_type"), {
            "labels": ["Walking"], "datasets": [{"values": [2]}],
        })
        self.assertEqual(self.calls[-1][1]["filters"]["parent"], ["in", ["visible"]])

    def test_no_visible_sessions_never_queries_children(self):
        self.sessions[0]["visible"] = False
        self.assertEqual(self.distribution("P1", "exercise_type"), {
            "labels": [], "datasets": [{"values": []}],
        })
        self.assertEqual([doctype for doctype, _ in self.calls], ["Therapy Session"])

    def test_null_group_keeps_labels_and_values_aligned(self):
        self.sessions.append({"name": "legacy", "patient": "P1", "docstatus": 1, "therapy_type": None, "visible": True})
        result = self.distribution("P1", "therapy_type")
        self.assertEqual(result, {"labels": ["PT"], "datasets": [{"values": [1]}]})


if __name__ == "__main__":
    unittest.main()
