import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from rehab.role_catalog import FUNCTIONS, JOBS, WEBSITE_IDENTITIES


class SixJobScopeTest(unittest.TestCase):
    def setUp(self):
        framework = types.ModuleType("frappe")
        framework.local = types.SimpleNamespace(request=None, form_dict={})
        framework.session = types.SimpleNamespace(user="staff")
        framework.get_roles = lambda user: ["Rehab Therapist"]
        spec = importlib.util.spec_from_file_location(
            "six_job_scope_fixture", Path(__file__).resolve().parents[1] / "rehab" / "function_access.py"
        )
        self.access = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"frappe": framework}):
            spec.loader.exec_module(self.access)
        self.framework = framework
        self.grants = {"Rehab Refund Reviewer"}
        self.access.assigned_functions = lambda user: self.grants

        def directory():
            return self.access.business_functions()

        directory.__module__ = "rehab.billing_v11_api"
        self.directory = self.access.business_action(directory)

    def request(self, path, cmd=None):
        self.framework.local.request = types.SimpleNamespace(path=path)
        self.framework.local.form_dict = {"cmd": cmd}

    def test_six_roles_and_distinct_individual_qualifications(self):
        self.assertEqual(len(JOBS), 6)
        self.assertFalse(JOBS.keys() & FUNCTIONS.keys())
        self.assertEqual(WEBSITE_IDENTITIES, {"Rehab Patient Portal", "Rehab Checkin Terminal"})

    def test_authorized_entry_and_revocation(self):
        self.request("/api/method/rehab.billing_v11_api.directory")
        self.assertIn("Rehab Refund Reviewer", self.directory())
        self.assertNotIn("Rehab Refund Reviewer", self.access.business_functions())
        self.grants.clear()
        self.assertNotIn("Rehab Refund Reviewer", self.directory())

    def test_native_requests_keep_native_permissions(self):
        for path in ("/api/resource/Role", "/desk", "/api/method/frappe.client.get_list"):
            self.request(path, "rehab.billing_v11_api.directory")
            self.assertEqual(self.directory(), {"Rehab Therapist"})
        self.request("/api/method/rehab.billing_v11_api.directory", "frappe.client.get_list")
        self.assertEqual(self.directory(), {"Rehab Therapist"})

    def test_failed_action_restores_scope(self):
        @self.access.business_action
        def fail():
            raise ValueError("invalid request")

        with self.assertRaises(ValueError):
            fail()
        self.assertFalse(self.access.in_business_action())
