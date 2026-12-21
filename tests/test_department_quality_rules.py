import unittest

from rehab.department_quality_rules import followups, orders, outcomes, outpatient_nodes, workload


class DepartmentQuality(unittest.TestCase):
    def test_order_rate_weights_visits_not_orders_or_reservations(self):
        base = dict(
            project="甲",
            planned=10,
            completed=3,
            reserved=5,
            status="Authorized",
            stop=None,
            flags=[],
        )
        report = orders(
            [
                base,
                dict(base, planned=1, completed=1, reserved=0),
                dict(base, stop="Stopped"),
                dict(base, flags=["inconsistent", "expired"], completed=None),
                dict(base, status="Pending Review", flags=["review"]),
            ]
        )
        self.assertEqual((report["planned"], report["completed"], report["reserved"]), (11, 4, 5))
        self.assertEqual(report["excluded"], 3)
        self.assertEqual(report["flagged"], 2)
        self.assertEqual(sum(s["count"] for s in report["signals"]), 3)
        self.assertEqual(report["projects"][0]["completed"], 4)

    def test_workload_uses_unique_patients_and_real_intervals_and_hides_logins(self):
        run = dict(
            name="run1",
            patient="P-901",
            actor="one@example.org",
            encounter="pe:test",
            start="2026-01-01 23:55:00",
            end="2026-01-02 00:10:00",
        )
        report = workload(
            [
                run,
                dict(run, name="two", encounter="ip:2"),
                dict(run, name="three", actor="private@example.org"),
            ],
            {"one@example.org": "甲"},
        )
        self.assertNotIn("@", str(report))
        self.assertNotIn(run["patient"], str(report))
        self.assertEqual(report["patients"], 1)
        self.assertEqual(report["minutes"], 45)
        self.assertEqual(
            report["workers"][0],
            dict(label="甲", patients=1, executions=2, outpatient=1, inpatient=1, minutes=30),
        )
        for rows in ([run, run], [dict(run, start="2026-01-02 01:10:00")]):
            with self.assertRaises(ValueError):
                workload(rows, {})

    def test_outcome_direction_and_missing_baselines(self):
        row = dict(
            baseline={"score": 0},
            current={"score": 2},
            title="量表",
            fingerprint="first",
            direction="HigherBetter",
        )
        data = outcomes(
            [
                row,
                dict(row, direction="HigherWorse", fingerprint="second"),
                dict(row, current={"score": 0}),
                dict(row, direction=None),
                dict(row, baseline=None),
                None,
            ]
        )
        self.assertEqual(
            [data[k] for k in ("improved", "declined", "same", "unknown", "unmatched")],
            [1, 1, 1, 1, 2],
        )
        self.assertEqual(len(data["scales"]), 2)
        self.assertEqual(outcomes([])["scales"], [])

    def test_retries_and_deferrals_do_not_create_contacts(self):
        event = dict(action="activate", status="Active", due_on="2026-10-01")
        events = [
            dict(event, action="draft", status="Draft"),
            event,
            dict(event, action="contact", values={"outcome": "NoAnswer"}, due_on="2026-10-02"),
            dict(event, action="schedule", due_on="2026-10-03"),
            dict(event, action="contact", values={"outcome": "Completed"}, due_on="2026-10-05"),
            dict(event, action="review", due_on="2026-10-05"),
        ]
        rows = outpatient_nodes(events, "Active", "2026-10-05")
        self.assertEqual(rows, [("2026-10-03", "Completed"), ("2026-10-05", "Pending")])
        self.assertEqual(
            followups(rows, "2026-10-01", "2026-10-05"),
            dict(completed=1, pending=1, overdue=0, failed=0),
        )
        events.append(dict(event, action="withdraw", status="Withdrawn", due_on=None))
        self.assertEqual(outpatient_nodes(events, "Withdrawn", None), rows[:1])
        with self.assertRaises(ValueError):
            outpatient_nodes(events, "Active", None)

    def test_declines_are_not_successes_and_cancelled_rows_do_not_count(self):
        due = "2026-10-03"
        decline = outpatient_nodes(
            [
                dict(action="activate", status="Active", due_on=due),
                dict(
                    action="contact", status="Active", values={"outcome": "Declined"}, due_on=None
                ),
            ],
            "Active",
            None,
        )
        rows = decline + [
            (due, "Cancelled"),
            (due, "Superseded"),
            (due, "Pending"),
            ("2026-11-10", "Pending"),
        ]
        self.assertEqual(
            followups(rows, "2026-10-01", "2026-10-04"),
            dict(completed=0, pending=1, overdue=1, failed=1),
        )
