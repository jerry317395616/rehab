from datetime import datetime, timedelta
import unittest

from rehab.dispatch_availability import calendar_hint, horizon, priority
from rehab.booking_rules import fixed_starts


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
        self.assertIsNone(self.hint(late, [], expires=self.day.date())["first_gap"])
        self.assertEqual(self.hint(late, [], expires=self.end.date())["first_gap"], str(self.at(23, 30)))
        self.assertIsNone(self.hint(late, [], structured=True)["first_gap"])
        self.assertEqual(self.hint(late, [])["first_gap"], str(self.at(23, 30)))
        early = self.hint(self.work, [])
        less_free = self.hint(self.work, [(self.at(11), self.at(12))])
        later = self.hint(self.work, [(self.at(8), self.at(8, 30))])
        self.assertEqual(sorted([later, less_free, early], key=priority), [early, less_free, later])
        self.assertLess(priority(later), priority(self.hint(None, [])))

    def test_minute_precision_preserves_second_level_assignment_rules(self):
        now = self.first + timedelta(seconds=13)
        self.assertEqual(horizon(self.first, now, now.date(), None)[0], self.first)
        self.assertEqual(horizon(now, now, now.date(), None)[0], now)
        self.assertEqual(self.hint(self.work, [], first=now)["first_gap"], str(self.at(8, 15)))

    def test_off_grid_fixed_starts_are_deduplicated_and_match_exact_duration(self):
        d = self.day.date()
        valid = dict(company="A", department="PT", weekday=d.weekday(), valid_from=d, valid_to=d,
                     starts_at="09:05", ends_at="09:35")
        others = [dict(valid, **change) for change in (
            {"enabled": 0}, {"department": "ST"}, {"company": "B"}, {"weekday": 2},
            {"valid_from": self.end.date(), "valid_to": self.end.date()}, {"ends_at": "09:30"},
        )]
        self.assertEqual(fixed_starts(others, "A", "PT", [d], 30), [])
        starts = fixed_starts([valid, *others, valid], "A", "PT", [d], 30)
        self.assertEqual(starts, [self.at(9, 5)])
        self.assertEqual(self.hint(self.work, [], fixed=starts)["first_gap"], str(self.at(9, 5)))
        self.assertIsNone(self.hint(self.work, [], fixed=[])["first_gap"])
        self.assertIsNone(self.hint(self.work, [], fixed=starts, first=self.at(9, 6))["first_gap"])
        self.assertIsNone(self.hint([(self.at(9), self.at(9, 30))], [], fixed=starts)["first_gap"])

    def test_private_conflict_only_excludes_starts_without_disclosing_workload(self):
        result = self.hint(self.work, [], conflicts=[(self.first, self.at(8, 20))])
        self.assertEqual(result["first_gap"], str(self.at(8, 30)))
        self.assertEqual(result["visible_booked_minutes"], 0)
        self.assertNotIn("conflicts", result)

    def test_visible_resource_only_task_is_not_a_staff_reservation(self):
        window = [(self.first, self.at(8, 30))]
        hint = self.hint(window, window, conflicts=[])
        self.assertEqual(hint["first_gap"], str(self.first))
        self.assertEqual(hint["visible_booked_minutes"], 30)
        self.assertEqual(self.hint(window, [], conflicts=window)["availability"], "occupied")

    def test_first_permitted_start_must_also_be_free(self):
        result = self.hint(self.work, [], conflicts=[(self.at(9), self.at(10))],
                           permitted=lambda left, right: left >= self.at(9))
        self.assertEqual(result["first_gap"], str(self.at(10)))
        self.assertEqual(self.hint(self.work, [], permitted=lambda *args: False)["availability"], "frequency")
