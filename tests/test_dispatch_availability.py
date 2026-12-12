from datetime import datetime, timedelta
import unittest

from rehab.dispatch_availability import calendar_hint, horizon, priority


class DispatchAvailabilityTests(unittest.TestCase):
    def setUp(self):
        self.day = datetime(2026, 12, 7)
        self.first = self.day + timedelta(hours=8)
        self.end = self.day + timedelta(days=1)
        self.work = [(self.first, self.at(12))]

    def at(self, hour, minute=0):
        return self.day + timedelta(hours=hour, minutes=minute)

    def hint(self, shifts, tasks, **kwargs):
        return calendar_hint(
            kwargs.pop("first", self.first), self.end, 30,
            kwargs.pop("days", {self.day.date()}), shifts, tasks, **kwargs,
        )

    def test_future_effective_day_and_expiring_order_limit(self):
        future = self.first + timedelta(days=10)
        self.assertEqual(horizon(future, self.first, self.day.date(), future.date()),
                         (future, self.end + timedelta(days=10)))
        self.assertEqual(horizon(future, self.first, self.day.date(), None)[1],
                         self.end + timedelta(days=16))
        self.assertEqual(self.hint([(self.end, self.end + timedelta(hours=4))], [])["availability"], "no_window")

    def test_effective_time_rounded_up_and_no_stitching_or_disallowed_days(self):
        hint = self.hint(self.work, [], first=self.at(8, 1))
        self.assertEqual(hint["first_gap"], str(self.at(8, 15)))
        self.assertEqual(self.hint(self.work, [], days=set())["availability"], "no_window")
        short = [(self.at(9), self.at(9, 15)), (self.at(9, 15), self.at(9, 30))]
        self.assertFalse(self.hint(short, [])["has_shift"])
        self.assertFalse(self.hint(self.work, [], first=self.at(11, 31))["has_shift"])

    def test_overlaps_and_long_appointments_are_clipped_and_not_double_counted(self):
        tasks = [(self.at(7), self.at(8, 15)), (self.at(8), self.at(9)),
                 (self.at(9, 30), self.at(10)), (self.at(23, 45), self.at(26))]
        hint = self.hint(self.work, tasks)
        self.assertEqual(hint["first_gap"], str(self.at(9)))
        self.assertEqual(hint["visible_booked_minutes"], 105)
        self.assertEqual(self.hint(self.work, self.work)["availability"], "occupied")

    def test_unavailable_sources_do_not_imply_free_time_or_block_assignment(self):
        self.assertEqual(self.hint(None, [])["availability"], "unknown")
        self.assertEqual(self.hint([], [])["availability"], "no_shift")
        hint = self.hint(self.work, None)
        self.assertEqual(hint["availability"], "shift_only")
        self.assertIsNone(hint["visible_booked_minutes"])
        self.assertIsNone(hint["first_gap"])

    def test_midnight_boundary_and_priority(self):
        late = [(self.at(23, 30), self.at(25))]
        self.assertIsNone(self.hint(late, [], structured=True)["first_gap"])
        self.assertEqual(self.hint(late, [])["first_gap"], str(self.at(23, 30)))
        early = self.hint(self.work, [])
        less_free = self.hint(self.work, [(self.at(11), self.at(12))])
        later = self.hint(self.work, [(self.at(8), self.at(8, 30))])
        self.assertEqual(sorted([later, less_free, early], key=priority), [early, less_free, later])
        self.assertLess(priority(later), priority(self.hint(None, [])))
