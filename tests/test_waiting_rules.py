"""Queue state projections and permitted administrative transitions."""

import unittest

from rehab import waiting_rules as queue


class WaitingRulesTest(unittest.TestCase):
    def test_direct_and_mandatory_arrival(self):
        for event in (None, "redirect"):
            self.assertEqual(queue.state("waiting", event, False), "waiting")
            self.assertEqual(queue.state("waiting", event, True), "registered")
        for event in ("arrive", "requeue", "redirect_signed"):
            self.assertEqual(queue.state("waiting", event, True), "waiting")

    def test_clinical_work_and_cancellation_take_precedence(self):
        for phase in ("active", "completed", "other"):
            for event in queue.EVENTS:
                self.assertEqual(queue.state(phase, event, True), phase)
            self.assertFalse(queue.options(phase, True, today=True, linked=False))
        self.assertEqual(queue.state("cancelled", "withdraw", False), "withdrawn")
        self.assertEqual(queue.state("cancelled", "miss", False), "cancelled")

    def test_checkin_before_call_and_review_before_requeue(self):
        self.assertNotIn("call", queue.options("waiting", False, today=True, linked=False))
        self.assertIn("call", queue.options("waiting", True, today=True, linked=False))
        self.assertNotIn("call", queue.options("waiting", True, today=False, linked=False))
        for state in ("missed", "absent"):
            self.assertEqual(queue.options(state, True, today=True, linked=True), ["requeue"])
            self.assertFalse(queue.options(state, True, today=False, linked=True))
        for state in queue.EVENTS.values():
            self.assertFalse(
                {"redirect", "withdraw"}.intersection(
                    queue.options(state, True, today=True, linked=True)
                )
            )

    def test_called_then_priority_then_time_order(self):
        rows = [
            ("waiting", "tail", 4, "d"),
            ("called", "call", 3, "b"),
            ("waiting", "arrive", 1, "c"),
            ("waiting", "priority", 5, "a"),
        ]
        self.assertEqual(
            [r[-1] for r in sorted(rows, key=lambda r: queue.rank(*r))], ["b", "a", "c", "d"]
        )
