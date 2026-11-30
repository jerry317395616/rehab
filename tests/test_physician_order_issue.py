"""Exercise the boundary between a physician issuing and a separate reviewer."""
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch


def validation_error(message, *_):
    raise ValueError(message)


class PhysicianIssueTest(TestCase):
    def setUp(self):
        names = ("frappe", "frappe.utils", "frappe.realtime", "rehab.protocol_api",
                 "rehab.clinical_v8_assessment", "rehab.project_availability", "rehab.permissions",
                 "rehab.screening_api", "rehab.clinical_v8_store", "rehab.clinical_v8_api",
                 "rehab.order_review_policy", "rehab.medical_staff", "rehab.assessment_api",
                 "rehab.treatment_hold_api", "rehab.workflow")
        self.modules = {name: MagicMock() for name in names}
        package = ModuleType("rehab")
        package.__path__ = [str(Path(__file__).parents[1] / "rehab")]
        for name, module in self.modules.items():
            if name.startswith("rehab."):
                setattr(package, name.split(".")[1], module)
        self.modules["rehab"] = package
        self.modules["rehab.screening_api"].atomic = lambda fn: fn
        self.frappe = self.modules["frappe"]
        self.frappe.session.user = "doctor"
        self.frappe.throw.side_effect = validation_error
        self.store = self.modules["rehab.clinical_v8_store"]
        self.store.deny.side_effect = PermissionError
        self.store.doctor.return_value = True
        self.store.V.live_roles.return_value = {"Rehab Physician"}
        self.modules["rehab.medical_staff"].doctor_account.return_value = True
        self.doc = SimpleNamespace(author="doctor", patient="P", encounter_key="pe:E", company="H")
        scope = patch.dict(sys.modules, self.modules)
        scope.start()
        self.addCleanup(scope.stop)
        self.orders = self.load("clinical_v8_orders")
        self.workflow = self.load("workflow")

    def load(self, name):
        spec = importlib.util.spec_from_file_location(name + "_under_test", Path(__file__).parents[1] / "rehab" / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def choose(self, item, required=False):
        self.orders.set_authorizing_doctor(item, self.doc, {"required": required, "reason": "规则"})

    def test_direct_doctor_needs_no_reviewer_role_and_replaces_obsolete_selection(self):
        item = {"kind": "Treatment", "clinical_reviewer": "old-reviewer"}
        with self.orders.workstation_issuance():
            self.choose(item)
        self.assertEqual(item["clinical_reviewer"], "doctor")
        self.store.staff.assert_called_with("doctor", "P", "pe:E", "H", professional=True)

    def test_required_review_cannot_be_self_or_another_unauthorized_doctor(self):
        with self.orders.workstation_issuance():
            for reviewer in ("", "doctor", "other"):
                with self.subTest(reviewer=reviewer), self.assertRaises((ValueError, PermissionError)):
                    self.choose({"kind": "Treatment", "clinical_reviewer": reviewer}, True)
            self.store.V.live_roles.return_value = {"Rehab Clinical Reviewer"}
            self.choose({"kind": "Treatment", "clinical_reviewer": "other"}, True)

    def test_client_cannot_choose_another_direct_issuer_or_discard_dispatch_permissions(self):
        with self.orders.workstation_issuance():
            self.modules["rehab.assessment_api"]._can_assign.return_value = False
            with self.assertRaises(PermissionError):
                self.choose({"kind": "Assessment"})
            self.frappe.session.user = "other"
            with self.assertRaises(PermissionError):
                self.choose({"kind": "Treatment"})
        with self.assertRaises(ValueError):
            self.choose({"kind": "Treatment"})

    def test_direct_assessment_creates_exact_per_order_task_receipt(self):
        self.doc.name = "order-a"
        self.doc.patient_episode = ""
        self.store.refs_for.return_value = [{"kind": "record", "name": "order-a"}]
        self.store.V.assign_plan.return_value = [{"name": "task-a"}]
        item = {"stage": "Initial", "due_date": "2030-01-01", "notes": "note"}
        self.orders.dispatch_assessment(self.doc, item, {}, "per-row-key", direct=True)
        self.assertEqual(self.doc.status, "Effective")
        args = self.modules["rehab.clinical_v8_api"].record_receipt.call_args.args
        self.assertEqual(args[:2], ("order_issue", "per-row-key"))
        self.assertEqual(args[4], [{"kind": "record", "name": "order-a"}, {"kind": "assessment", "name": "task-a"}])
        self.assertEqual(args[5], {"patient": "P", "encounter": "pe:E"})

    def test_native_submit_cannot_skip_rule_via_direct_or_legacy_route(self):
        doc = MagicMock(status="Draft", requested_by="doctor", clinical_reviewer="doctor", company="H", therapy_type="T")
        self.workflow.locked_order = MagicMock(return_value=doc)
        self.modules["rehab.order_review_policy"].review_requirement.return_value = {"required": True, "reason": "rule"}
        for physician_issue in (True, False):
            with self.subTest(direct=physician_issue), self.assertRaises(ValueError):
                self.workflow._prepare_submit("order", physician_issue=physician_issue)
        self.assertTrue(self.modules["rehab.order_review_policy"].review_requirement.call_args.kwargs["lock"])
