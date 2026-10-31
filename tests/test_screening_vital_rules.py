from datetime import date, datetime, time, timedelta, timezone
import unittest

from rehab.screening_vital_rules import measurement_time


class ScreeningVitalClockTests(unittest.TestCase):
    def test_explicit_midnight_in_database_and_python_forms(self):
        for clock in (timedelta(0), time(0), '00:00:00'):
            self.assertEqual(measurement_time(date(2026, 10, 25), clock), datetime(2026, 10, 25))

    def test_frappe_time_with_fractional_seconds(self):
        self.assertEqual(measurement_time('2026-10-25', timedelta(hours=13, microseconds=123)),
                         datetime(2026, 10, 25, 13, 0, 0, 123))

    def test_missing_and_invalid_are_not_inferred(self):
        for day, clock in ((None, '12:00:00'), ('', '12:00:00'), ('2026-10-25', None),
                           ('2026-10-25', ''), ('0000-00-00', '12:00:00'),
                           ('2026-10-25', timedelta(seconds=-1)),
                           ('2026-10-25', timedelta(days=1)),
                           ('2026-10-25', time(12, tzinfo=timezone.utc))):
            with self.subTest(day=day, clock=clock):
                self.assertIsNone(measurement_time(day, clock))
