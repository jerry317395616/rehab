import unittest
from datetime import datetime
from rehab.scheduling_rules import candidates, interval, overlaps, transition, operation, scheduling_operation


class SchedulingRulesTests(unittest.TestCase):
    def test_boundary_touching_slots_do_not_overlap(self):
        a, b = interval("2026-10-25 09:00", "2026-10-25 10:00")
        c, d = interval("2026-10-25 10:00", "2026-10-25 11:00")
        self.assertFalse(overlaps(a, b, c, d))
        self.assertTrue(overlaps(a, d, b, c))

    def test_invalid_intervals_are_rejected(self):
        for start, end in ((None, "bad"), ("bad", "bad"), ("2026-10-25 10:00", "2026-10-25 09:00"),
            ("2026-10-25 10:00", "2026-10-25 10:00"), ("2026-10-25 23:00", "2026-10-26 01:00"),
            ("2026-10-25 01:00", "2026-10-25 23:00"), ("2026-10-25T09:00+04:00", "2026-10-25T10:00+04:00"),
            ("2026-10-25 09:00:01", "2026-10-25 10:00:00")):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                interval(start, end)

    def test_suggestions_fit_duration_and_search_window(self):
        result = list(candidates("2026-10-25 09:00", "2026-10-25 10:00", 30))
        self.assertEqual(len(result), 3)
        self.assertEqual([row[0].minute for row in result], [0, 15, 30])
        self.assertEqual(result[-1][1], datetime(2026, 10, 25, 10))

    def test_invalid_durations_are_rejected(self):
        for duration in (True, 0, -1, 721, 30.5, "30"):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                list(candidates("2026-10-25 09:00", "2026-10-25 10:00", duration))

    def test_only_assignee_accepts_and_completes_in_sequence(self):
        self.assertEqual(transition("Scheduled", "accept", assignee=True), "Accepted")
        self.assertEqual(transition("Accepted", "complete", assignee=True), "Completed")
        for state, action, kwargs in (("Scheduled", "complete", {"assignee": True}),
            ("Accepted", "accept", {"assignee": True}), ("Scheduled", "accept", {"manager": True}),
            ("Accepted", "complete", {"manager": True})):
            with self.subTest(state=state, action=action), self.assertRaises(ValueError):
                transition(state, action, **kwargs)

    def test_closed_tasks_never_reopen(self):
        for state in ("Completed", "Not Completed", "Cancelled"):
            for action in ("accept", "complete", "not_completed", "cancel", "reschedule", "transfer"):
                with self.subTest(state=state, action=action), self.assertRaises(ValueError):
                    transition(state, action, assignee=True, manager=True)

    def test_replanning_resets_acceptance_and_cancellation_requires_planner(self):
        for action in ("reschedule", "transfer"):
            self.assertEqual(transition("Accepted", action, manager=True), "Scheduled")
        with self.assertRaises(ValueError):
            transition("Scheduled", "cancel", assignee=True)
        self.assertEqual(transition("Scheduled", "not_completed", assignee=True), "Not Completed")

    def test_capability_does_not_escape_an_exception(self):
        with self.assertRaises(RuntimeError):
            with scheduling_operation("schedule"):
                self.assertEqual(operation(), "schedule")
                with scheduling_operation("transfer"):
                    self.assertEqual(operation(), "transfer")
                self.assertEqual(operation(), "schedule")
                raise RuntimeError()
        self.assertIsNone(operation())


if __name__ == "__main__":
    unittest.main()
