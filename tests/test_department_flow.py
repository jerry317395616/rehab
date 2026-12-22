import unittest
from datetime import datetime, timedelta

from rehab.department_flow_rules import assignment, appointment, contacts, documentation, series


class DepartmentFlow(unittest.TestCase):
    def test_daily_boundaries_and_no_identifiers(self):
        days = series(
            "billing",
            "2026-11-25",
            "2026-12-01",
            [("one-secret", "2026-11-25", "pending"), ("two-secret", "2026-12-01", "settled")],
        )
        self.assertEqual(len(days), 7)
        self.assertEqual(days[0]["counts"]["pending"], 1)
        self.assertEqual(days[-1]["counts"]["settled"], 1)
        self.assertEqual(sum(days[1]["counts"].values()), 0)
        self.assertNotIn("secret", str(days))

    def test_duplicate_unknown_and_outside_rejected(self):
        item = ("one", "2026-12-01", "settled")
        for invalid in (item, ("same", "2026-12-02", "settled"), ("two", "2026-11-27", "missing")):
            with self.assertRaises(ValueError):
                series("billing", "2026-11-25", "2026-12-01", [item, invalid])
        with self.assertRaises(ValueError):
            series("billing", "2026-11-01", "2026-12-01", [])

    def test_end_time_does_not_mark_an_in_progress_appointment_late(self):
        now = datetime(2026, 12, 2, 12)
        self.assertEqual(appointment("Scheduled", now, now), "upcoming")
        self.assertEqual(appointment("Accepted", now, now + timedelta(seconds=1)), "overdue")
        self.assertEqual(appointment("Cancelled", now, now), "cancelled")
        self.assertEqual(appointment("Not Completed", now, now), "missed")

    def test_order_priorities_and_evidence(self):
        row = dict(stop=None, status="Authorized", flags=["unassigned", "returned"])
        self.assertEqual(assignment(row), "returned")
        self.assertEqual(assignment(dict(row, stop="Stopped")), "other")
        self.assertEqual(assignment(dict(row, flags=["invalid", "expiring"])), "review")
        self.assertEqual(documentation(True, False), "noSummary")
        self.assertEqual(documentation(False, True), "noFinal")
        self.assertEqual(documentation(False, False), "neither")

    def test_followup_contacts_by_due_day(self):
        nodes = [
            ("2026-12-01", "Completed"),
            ("2026-12-02", "Pending"),
            ("2026-12-03", "Pending"),
            ("2026-12-04", "Pending"),
        ]
        self.assertEqual(
            [r[2] for r in contacts(nodes, "2026-12-01", "2026-12-03")],
            ["contacted", "overdue", "today"],
        )
