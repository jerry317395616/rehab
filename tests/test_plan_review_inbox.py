"""Exercise the isolated plan packet with in-memory records and no site writes."""

import importlib.util
import json
import sys
import unittest
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from rehab.assessment_rules import digest
from rehab.clinical_v8_rules import require_review, text


class Row(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


def deny(*args):
    raise PermissionError()


def load():
    def getdate(value=None):
        return date.fromisoformat(value) if value else date(2026, 12, 22)

    frappe = MagicMock()
    frappe.session.user = "other"
    frappe.db.get_value.return_value = Row(name="grant", modified="1", valid_until="2026-12-31")
    store = MagicMock(RECORD="workspace", EVENT="event", deny=deny)
    store.V.ident.side_effect = lambda x: x
    store.V.live_roles.return_value = {"Rehab Physician"}
    store.rule.side_effect = lambda fn, *args: fn(*args)
    store.text = text
    store._visible_link.return_value = True
    mod = SimpleNamespace
    station = MagicMock()
    modules = {
        "frappe": frappe,
        "frappe.utils": mod(getdate=getdate, now_datetime=lambda: "now"),
        "rehab": mod(
            assessment_api=MagicMock(),
            charge_access=MagicMock(),
            doctor_workstation=station,
            clinical_v8_store=store,
        ),
        "rehab.assessment_rules": mod(digest=digest),
        "rehab.clinical_v8_models": mod(controlled=nullcontext),
        "rehab.clinical_v8_reports": mod(marker=lambda *args: {"status": "Current"}),
        "rehab.clinical_v8_rules": mod(require_review=require_review),
        "rehab.function_access": mod(
            GRANT="grant",
            business_whitelist=lambda **kwargs: lambda fn: fn,
            company_function=MagicMock(return_value=True),
        ),
        "rehab.patient_episode_rules": mod(EPISODE="episode"),
        "rehab.protocol_api": mod(version=lambda plan, v: None if v == plan.modified else deny()),
    }
    path = Path(__file__).parents[1] / "rehab" / "plan_review_inbox.py"
    spec = importlib.util.spec_from_file_location("scoped_review", path)
    obj = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(obj)
    return obj


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.api = load()
        self.value = dict(
            title="test",
            goals=["g"],
            physician="doctor",
            items=[dict(therapy_type="A")],
            ends_on="2026-12-31",
        )
        self.plan = Row(
            kind="Plan",
            name="A",
            author="doctor",
            reviewer="other",
            status="Pending Review",
            revision=1,
            patient="P",
            company="C",
            encounter_key="pe:E",
            patient_episode="EP",
            content_json=json.dumps(self.value),
            modified="m",
            content_digest="hash",
            save=MagicMock(),
        )
        self.api.frappe.get_doc.return_value = self.plan
        self.payload = dict(
            name="A", decision="approve", note="同意模拟方案", modified="m", confirmed=True
        )

    def test_only_first_outpatient_version(self):
        self.assertTrue(self.api._supported(self.plan, self.value))
        for patch_ in [
            dict(previous_record="old"),
            dict(revision=2),
            dict(kind="Goal"),
            dict(patient_episode=None),
            dict(encounter_key="ip:E"),
        ]:
            self.assertFalse(self.api._supported(Row(self.plan, **patch_), self.value))
        for fields in [
            dict(items=[dict(reuse_order="old")]),
            dict(physician="other"),
            dict(special_arrangement="custom"),
            dict(evaluations=[{"other": {}}]),
        ]:
            self.assertFalse(self.api._supported(self.plan, dict(self.value, **fields)))

    def test_grant_requires_same_institution_and_valid_expiry(self):
        self.assertTrue(self.api._grant("other", "C"))
        self.assertEqual(self.api.frappe.db.get_value.call_args.args[1]["grant_company"], "C")
        for until in [None, "2026-12-01"]:
            self.api.frappe.db.get_value.return_value.valid_until = until
            self.assertFalse(self.api._grant("other", "C"))
        self.api.company_function.return_value = False
        self.assertFalse(self.api._grant("other", "C"))

    def test_assignment_matches_current_user_not_supplied_actor(self):
        for who in ("doctor", "stranger"):
            self.api.frappe.session.user = who
            with self.assertRaises(PermissionError):
                self.api._assigned("A")
            self.assertEqual(self.api.frappe.db.exists.call_args.args[1]["reviewer"], who)

    def test_stale_event_is_not_a_grant(self):
        ref = dict(modified="m", reviewer="other", content_digest="hash", review_basis="scope")
        for delta in [
            dict(modified="old"),
            dict(reviewer="third"),
            dict(content_digest="new"),
            dict(review_basis=None),
        ]:
            self.api.frappe.db.get_value.return_value = Row(
                snapshot_json=json.dumps(dict(ref, **delta))
            )
            self.assertIsNone(self.api._submission(self.plan))
        self.api.frappe.db.get_value.return_value = Row(snapshot_json=json.dumps(ref))
        self.assertEqual(self.api._submission(self.plan), ("scope", ""))

    def test_changed_evidence_blocks_decision(self):
        self.api._submission = lambda plan: ("scope", "")
        self.api._basis = lambda *args: ("new", {})
        with self.assertRaises(PermissionError):
            self.api.decide(self.payload)
        self.plan.save.assert_not_called()

    def test_unconfirmed_invalid_and_stale_requests(self):
        self.api._assigned = lambda *args, **kwargs: (self.plan, {})
        for delta in [
            dict(decision="bad"),
            dict(modified="old"),
            dict(confirmed=False),
            dict(confirmed=1),
            dict(note=" "),
        ]:
            with self.assertRaises((PermissionError, ValueError)):
                self.api.decide(dict(self.payload, **delta))
        self.plan.save.assert_not_called()

    def test_only_decision_no_clinical_content_in_receipt(self):
        self.api._assigned = lambda *args, **kwargs: (self.plan, {})
        result, refs, extra = self.api.decide(self.payload)
        self.assertEqual(result, dict(name="A", status="Effective"))
        self.assertEqual(refs, [dict(kind="company", name="C")])
        self.assertEqual(extra, {})
        self.api.store.log.assert_called_once()
        with self.assertRaises(ValueError):
            self.api.decide(self.payload)
        self.plan.save.assert_called_once()

    def test_return_does_not_activate(self):
        self.api._assigned = lambda *args, **kwargs: (self.plan, {})
        self.api.decide(dict(self.payload, decision="return"))
        self.assertEqual(self.plan.status, "Returned")
        self.assertFalse(self.plan.effective_at)

    def test_no_context_mix(self):
        self.assertTrue(self.api._bound(self.plan, self.plan))
        for delta in [dict(patient="else"), dict(company="else"), dict(encounter_key="pe:else")]:
            self.assertFalse(self.api._bound(self.plan, Row(self.plan, **delta)))
