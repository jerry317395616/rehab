"""Checks for the physician's order-to-native-plan handoff."""
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch


class CoursePlanTest(TestCase):
    def setUp(self):
        packages = {name: MagicMock() for name in (
            "frappe", "frappe.utils", "rehab.protocol_api", "rehab.screening_api",
            "rehab.state", "rehab.treatment_hold_api",
        )}
        package = ModuleType("rehab")
        for name in ("charge_access", "clinical_v8_api", "clinical_v8_store", "doctor_workstation", "patient_episode_api"):
            setattr(package, name, MagicMock())
        packages["rehab"] = package
        frappe = self.frappe = packages["frappe"]
        frappe.whitelist.side_effect = lambda **_options: lambda fn:fn
        frappe.throw.side_effect = ValueError
        packages["rehab.screening_api"].atomic = lambda fn:fn
        file = Path(__file__).parents[1] / "rehab" / "patient_course_console.py"
        spec = importlib.util.spec_from_file_location("course_test_module", file)
        self.api = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, packages):
            spec.loader.exec_module(self.api)
        self.order = SimpleNamespace(name="order", patient="patient", company="hospital",
            therapy_type="project", sessions_planned=6, start_date="2026-11-29")
        frappe.get_meta.return_value.is_submittable = 0
        self.native = MagicMock()
        frappe.get_doc.return_value = self.native

    def test_plan_requirements_report_only_missing_native_rights(self):
        rights = set()
        self.api.access.can.side_effect = lambda dt, right: dt == "Therapy Plan" and right in rights
        self.assertEqual(self.api._plan_permissions(True), dict(
            can_read_plan=False, can_create_plan=False, plan_missing_permissions=["read", "create"]))
        rights.add("read")
        self.assertEqual(self.api._plan_permissions(True)["plan_missing_permissions"], ["create"])
        rights.add("create")
        self.assertTrue(self.api._plan_permissions(True)["can_create_plan"])
        self.frappe.get_meta.return_value.is_submittable = 1
        self.assertEqual(self.api._plan_permissions(True), dict(
            can_read_plan=True, can_create_plan=False, plan_missing_permissions=["submit"]))
        self.assertFalse(self.api._plan_permissions(False)["plan_missing_permissions"])
        rights.add("submit")
        self.assertTrue(self.api._plan_permissions(True)["can_create_plan"])
        self.assertFalse(self.api._plan_permissions(False)["can_create_plan"])

    def test_new_plan_uses_order_including_project_and_quantity(self):
        self.frappe.db.sql.return_value = []
        self.assertIs(self.api._execution_plan(self.order, "physician"), self.native)
        self.api.access.require.assert_called_once_with("Therapy Plan", "create", self.native)
        self.native.insert.assert_called_once_with()
        self.native.submit.assert_not_called()
        self.frappe.get_doc.assert_called_once_with(dict(doctype="Therapy Plan", rehab_order="order",
            patient="patient", company="hospital", practitioner="physician", start_date="2026-11-29",
            therapy_plan_details=[dict(therapy_type="project", no_of_sessions=6)]))

    def test_existing_plan_is_reused_only_for_the_same_patient_and_project(self):
        self.frappe.db.sql.return_value = [("plan",)]
        plan = self.api.access.checked.return_value
        plan.patient,plan.company,plan.docstatus = "patient","hospital",0
        plan.therapy_plan_details = [SimpleNamespace(therapy_type="project",no_of_sessions=2)]
        self.assertIs(self.api._execution_plan(self.order, "physician"), plan)
        plan.patient = "other"
        with self.assertRaises(ValueError): self.api._execution_plan(self.order, "physician")
        plan.patient = "patient"
        plan.therapy_plan_details = []
        with self.assertRaises(ValueError): self.api._execution_plan(self.order, "physician")
        self.frappe.get_doc.assert_not_called()

    def test_duplicate_native_plans_and_failed_native_permission_block_creation(self):
        self.frappe.db.sql.return_value = [("a",), ("b",)]
        with self.assertRaises(ValueError): self.api._execution_plan(self.order, "physician")
        self.frappe.db.sql.return_value = []
        self.api.access.require.side_effect = PermissionError
        with self.assertRaises(PermissionError): self.api._execution_plan(self.order, "physician")
        self.native.insert.assert_not_called()

    def test_submittable_site_requires_submit_permission_and_native_submit(self):
        self.frappe.db.sql.return_value = []
        self.frappe.get_meta.return_value.is_submittable = 1
        self.api._execution_plan(self.order, "physician")
        self.api.access.require.assert_any_call("Therapy Plan", "submit", self.native)
        self.native.submit.assert_called_once_with()

    def test_create_context_is_confined_to_the_checked_document_and_is_reset_on_error(self):
        self.frappe.session.user = "qa-physician"
        self.frappe.db.sql.return_value = []

        def check():
            self.assertTrue(self.api.creating_plan("qa-physician", self.native))
            self.assertFalse(self.api.creating_plan("another", self.native))
            self.assertFalse(self.api.creating_plan("qa-physician", MagicMock()))
            raise ValueError("aborted")

        self.native.insert.side_effect = check
        with self.assertRaisesRegex(ValueError, "aborted"):
            self.api._execution_plan(self.order, "physician")
        self.assertFalse(self.api.creating_plan("qa-physician", self.native))
