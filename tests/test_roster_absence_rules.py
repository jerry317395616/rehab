from datetime import date, datetime, timedelta
from unittest import TestCase

from rehab.roster_absence_rules import leave_periods, partial, remaining, trip_period


class RosterAbsenceTests(TestCase):
    def test_inclusive_leave_skips_hr_holidays_and_keeps_exact_half_day(self):
        first, half, last = (date(2026, 11, day) for day in (7, 8, 9))
        rows = list(leave_periods(first, last, half, partial(timedelta(hours=9), "12:00:00"), {first}))
        self.assertEqual(rows, [
            (datetime(2026, 11, 8, 9), datetime(2026, 11, 8, 12), False),
            (datetime(2026, 11, 9), datetime(2026, 11, 10), False),
        ])
        self.assertEqual(list(leave_periods(half, half, half, None, set())), [
            (datetime(2026, 11, 8), datetime(2026, 11, 9), True),
        ])

    def test_half_day_requires_ordered_minute_times_and_at_most_twelve_hours(self):
        for start, end in [(None, "12:00"), ("13:00", "10:00"), ("00:00", "12:01"),
                           ("08:00:30", "12:00"), (timedelta(days=1), "12:00")]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                partial(start, end)

    def test_travel_includes_stay_and_overlapping_absences_are_subtracted_once(self):
        at = lambda hour: datetime(2026, 11, 8, hour)
        self.assertEqual(trip_period([(at(13), at(14)), (at(9), at(10))]), (at(9), at(14)))
        self.assertEqual(list(remaining(at(8), at(17), [(at(9), at(12)), (at(11), at(14)), (at(15), at(17))])),
                         [(at(8), at(9)), (at(14), at(15))])
        self.assertEqual(list(remaining(at(8), at(9), [(at(9), at(10))])), [(at(8), at(9))])
