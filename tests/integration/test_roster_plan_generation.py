"""Roster receipts, transaction boundaries and display projections on an isolated site."""

import json
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.utils import getdate

from rehab import roster_api as R, roster_console as roster


class RosterPlanGenerationTests(TestCase):
    def setUp(self):
        assert frappe.local.site.startswith("test_") and frappe.conf.mute_emails and frappe.conf.pause_scheduler
        frappe.set_user("Administrator")
        frappe.db.savepoint("test_roster_plan")
        self.addCleanup(frappe.db.rollback, save_point="test_roster_plan")
        # This receipt fixture uses the test actor for two unavailable periods.
        # Its native account has no employment record or clinical credentials.
        self.enterContext(patch.object(roster.S, "can_use_account", return_value=True))
        self.day = getdate() + timedelta(days=6)
        self.title = "Roster-" + uuid4().hex[:12]
        department = frappe.get_doc(dict(doctype="Medical Department", department=self.title)).insert()
        self.plan = roster.save_plan(dict(
            plan_title=self.title, company=frappe.get_all("Company", pluck="name", limit=1)[0],
            department=department.name, starts_on=str(self.day), ends_on=str(self.day),
            people=[dict(therapist="Administrator", evidence="private credential note")],
            slots=[dict(weekday=self.day.weekday(), start=left, end=right, kind="Rest", projects=[])
                   for left, right in (("07:00", "07:30"), ("13:00", "13:30"))],
            reason="测试排班计划",
        ))

    def preview_token(self):
        preview = roster.preview_generation(dict(
            name=self.plan["name"], modified=self.plan["modified"], starts_on=str(self.day),
            ends_on=str(self.day), therapists=["Administrator"], reason="核对后生成",
        ))
        self.assertTrue(preview["can_confirm"], preview["rows"])
        token = preview["token"]
        self.addCleanup(frappe.cache.delete_value, "rehab_roster_preview:" + token)
        return token

    def test_receipt_survives_expired_preview_without_repeating_slots_or_audit(self):
        token = self.preview_token()
        result = roster.confirm_generation({"token": token})
        self.assertEqual(result["created"], 2)
        frappe.cache.delete_value("rehab_roster_preview:" + token)
        history = len(roster.get_history(self.plan["name"]))
        self.assertEqual(roster.confirm_generation({"token": token}), result)
        self.assertEqual(len(roster.get_history(self.plan["name"])), history)
        self.assertEqual(roster.get_generated(self.plan["name"])["total"], 2)

    def test_second_failure_rolls_back_first_row_and_allows_same_token_to_retry(self):
        token = self.preview_token()
        with patch.object(R, "project_slot", side_effect=[None, frappe.ValidationError("row 2 failed")]):
            with self.assertRaisesRegex(frappe.ValidationError, "row 2 failed"):
                roster.confirm_generation({"token": token})
        self.assertEqual(roster.get_generated(self.plan["name"])["total"], 0)
        self.assertEqual(roster.confirm_generation({"token": token})["created"], 2)

    def test_expired_unconfirmed_preview_cannot_write(self):
        token = self.preview_token()
        frappe.cache.delete_value("rehab_roster_preview:" + token)
        with self.assertRaises(frappe.PermissionError):
            roster.confirm_generation({"token": token})
        self.assertEqual(roster.get_generated(self.plan["name"])["total"], 0)

    def test_hidden_links_omit_the_persons_evidence(self):
        with patch.object(roster, "readable_users", return_value={}):
            view = roster.get_plan(self.plan["name"])
        self.assertTrue(view["hidden_links"])
        self.assertFalse(view["can_write"])
        self.assertFalse(view["can_generate"])
        self.assertEqual(view["staff_summary"], [])
        self.assertNotIn("private credential note", json.dumps(view))

    def test_directory_exposes_split_periods_without_person_or_project_details(self):
        with patch.object(roster, "readable_users", return_value={}):
            result = roster.get_plans(keyword=self.title)
        self.assertEqual(result["total"], 1)
        row = result["data"][0]
        self.assertTrue(row["hidden_links"])
        self.assertEqual(row["weekly_slots"], [
            dict(weekday=self.day.weekday(), start="07:00", end="07:30", kind="Rest"),
            dict(weekday=self.day.weekday(), start="13:00", end="13:30", kind="Rest"),
        ])
        self.assertEqual(len(row["weekly_slots"]), row["slots_count"])
        self.assertNotIn("people", row)
        self.assertNotIn("slots", row)
        self.assertNotIn("private credential note", json.dumps(row))

    def test_unreadable_conflict_has_no_external_interval_or_record_id(self):
        other = frappe._dict(name="hidden-row", starts_at="07:01", ends_at="18:58")
        with patch.object(roster.A, "query", return_value=[]):
            with self.assertRaises(frappe.ValidationError) as conflict:
                roster.occupied(R.SLOT, other, "已有班次重叠", "roster_details", "核对已有班次。")
        self.assertEqual(conflict.exception.roster_issue, dict(target="roster_details", instruction="核对已有班次。"))
        self.assertNotIn("hidden-row", str(conflict.exception))
