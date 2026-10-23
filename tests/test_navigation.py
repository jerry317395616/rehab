"""Boundaries for per-user report defaults; no document writes are available."""

import copy
import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


class PermissionDenied(Exception):
    pass


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.company = "康复中心"
        self.visible = [{"name": self.company}]
        self.query_denied = False
        self.calls = []
        fake = types.ModuleType("frappe")
        fake.PermissionError = PermissionDenied
        fake.defaults = types.SimpleNamespace(get_user_default=lambda key: self.company)
        fake.get_list = self.get_list
        path = Path(__file__).parents[1] / "rehab" / "navigation.py"
        spec = importlib.util.spec_from_file_location("_rehab_navigation_under_test", path)
        self.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"frappe": fake}):
            spec.loader.exec_module(self.module)

    def get_list(self, doctype, **kwargs):
        self.calls.append((doctype, kwargs))
        if self.query_denied:
            raise PermissionDenied("Company denied")
        return self.visible

    def report(self, **overrides):
        return {
            "type": "Link", "link_type": "Report", "link_to": self.module.REPORT_NAME,
            **overrides,
        }

    def boot(self, rows=None):
        return {"module_sidebars": {"Rehab": {"items": rows or [self.report()]}}}

    def test_visible_default_is_added_only_to_target_rehab_report(self):
        target = self.report()
        other_report = self.report(link_to="Other Report")
        other_kind = self.report(link_type="DocType")
        medical_report = self.report()
        boot = self.boot([target, other_report, other_kind])
        boot["module_sidebars"]["Healthcare"] = {"items": [medical_report]}
        before_other = copy.deepcopy([other_report, other_kind, medical_report])
        self.module.add_report_defaults(boot)
        self.assertEqual(json.loads(target["filters"]), [["Therapy Plan", "company", "=", self.company]])
        self.assertEqual([other_report, other_kind, medical_report], before_other)
        self.assertEqual(self.calls, [("Company", {
            "filters": {"name": self.company}, "fields": ["name"], "limit_page_length": 1,
        })])
        self.module.add_report_defaults(boot)
        self.assertEqual(len(self.calls), 1)

    def test_custom_or_malformed_filters_are_never_overridden(self):
        for filters in (
            json.dumps([["Therapy Plan", "company", "=", "Another Company"]]),
            json.dumps([["Therapy Plan", "status", "=", "Completed"]]),
            "not valid JSON", "{}", "null", {"company": "Another Company"},
        ):
            with self.subTest(filters=filters):
                boot = self.boot([self.report(filters=filters)])
                before = copy.deepcopy(boot)
                self.module.add_report_defaults(boot)
                self.assertEqual(boot, before)
        self.assertEqual(self.calls, [])

    def test_missing_or_invisible_company_leaves_payload_unchanged(self):
        for company in (None, "", " ", ["Company A", "Company B"], {"name": "Company A"}):
            with self.subTest(company=company):
                self.company = company
                boot = self.boot()
                before = copy.deepcopy(boot)
                self.module.add_report_defaults(boot)
                self.assertEqual(boot, before)
        self.assertEqual(self.calls, [])
        self.company = "Denied Company"
        for visible, denied in (([], False), ([{"name": "Other Company"}], False), ([], True)):
            with self.subTest(visible=visible, denied=denied):
                self.visible, self.query_denied = visible, denied
                boot = self.boot()
                before = copy.deepcopy(boot)
                self.module.add_report_defaults(boot)
                self.assertEqual(boot, before)

    def test_empty_filter_forms_default_but_missing_rehab_does_no_query(self):
        for filters in (None, "", " ", "[]", " [ ] ", []):
            with self.subTest(filters=filters):
                target = self.report(filters=filters)
                self.module.add_report_defaults(self.boot([target]))
                self.assertEqual(json.loads(target["filters"]), [["Therapy Plan", "company", "=", self.company]])
        self.calls.clear()
        for boot in ({}, {"module_sidebars": {}}, {"module_sidebars": {"Healthcare": {"items": [self.report()]}}}):
            before = copy.deepcopy(boot)
            self.module.add_report_defaults(boot)
            self.assertEqual(boot, before)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
