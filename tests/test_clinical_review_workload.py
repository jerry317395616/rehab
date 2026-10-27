"""Contract tests for bounded, permission-scoped clinical review counts."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class Row(dict):
    __getattr__ = dict.get


class Denied(Exception):
    pass


class ReviewWorkloadTests(unittest.TestCase):
    def setUp(self):
        self.events = [
            Row(name="e1", rehab_order="o1", actor="doctor-a", action="Accepted", from_status="Pending Review", to_status="Awaiting Signature"),
            Row(name="e2", rehab_order="o2", actor="doctor-a", action="Rejected", from_status="Pending Review", to_status="Rejected"),
            Row(name="e3", rehab_order="o3", actor="doctor-b", action="Accepted", from_status="Pending Review", to_status="Awaiting Signature"),
            Row(name="e4", rehab_order="o4", actor="doctor-b", action="Accepted", from_status="Draft", to_status="Awaiting Signature"),
        ]
        self.orders = {f"o{i}": Row(patient=f"p{i}", company="hospital") for i in range(1, 5)}
        self.denied = set()
        self.hidden_links = set()
        self.fake = types.ModuleType("frappe")
        self.fake.PermissionError = Denied
        self.fake.has_permission = lambda dt, action, **kw: (dt, getattr(kw.get("doc"), "name", None)) not in self.denied and (dt, None) not in self.denied
        self.fake.get_list = lambda dt, **kw: self.events
        self.fake.get_doc = lambda dt, name: self.orders[name] if dt == "Rehab Order" else Row(name=name)
        permissions = types.ModuleType("rehab.protocol_permissions")
        permissions.fields_allowed = lambda dt, fields: (dt, "fields") not in self.denied
        assessments = types.ModuleType("rehab.assessment_api")
        assessments._visible_link = lambda dt, name: (dt, name) not in self.hidden_links
        self.modules = patch.dict(sys.modules, {"frappe": self.fake, "rehab.protocol_permissions": permissions, "rehab.assessment_api": assessments})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        path = Path(__file__).parents[1] / "rehab" / "dashboard_metrics.py"
        spec = importlib.util.spec_from_file_location("dashboard_metrics_under_test", path)
        self.metric = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.metric)

    def run_metric(self):
        return self.metric.clinical_review_workload("2026-10-22", "2026-10-28")

    def test_counts_real_confirmation_and_return_separately(self):
        self.assertEqual(self.run_metric()["rows"], [
            {"actor": "doctor-a", "accepted": 1, "rejected": 1},
            {"actor": "doctor-b", "accepted": 1, "rejected": 0},
        ])

    def test_revoked_patient_and_event_permissions_do_not_leak(self):
        self.hidden_links.add(("Patient", "p1"))
        self.denied.add(("Rehab Order Event", "e3"))
        self.assertEqual(self.run_metric()["rows"], [{"actor": "doctor-a", "accepted": 0, "rejected": 1}])

    def test_missing_field_or_doctype_permission_is_unavailable(self):
        for denial in (("Rehab Order Event", "fields"), ("Company", None)):
            self.denied.add(denial)
            self.assertFalse(self.run_metric()["available"])
            self.denied.remove(denial)

    def test_large_result_is_not_misrepresented_as_complete(self):
        self.metric.MAX_REVIEW_EVENTS = 2
        result = self.run_metric()
        self.assertFalse(result["available"])
        self.assertEqual(result["rows"], [])


if __name__ == "__main__":
    unittest.main()
