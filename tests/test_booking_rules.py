"""Calendar bounds, exact fixed slots and group identity invariants."""

import importlib.util
from datetime import datetime, timedelta
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "booking_rules", Path(__file__).resolve().parents[1] / "rehab/booking_rules.py"
)
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)


class BookingRulesTest(unittest.TestCase):
    def test_reasons_explain_in_shift_restrictions_before_off_duty_grid_points(self):
        gaps = ("未排班", "未分派")
        for limit in ("治疗次数超过医嘱固定日历周期上限。", "同一患者跨医嘱的项目组合计超过滚动时间窗上限。"):
            reasons = {"未排班": 80, "未分派": 4, "场地已满": 12, limit: 1}
            self.assertEqual(R.ranked_reasons(reasons, gaps), [limit, "场地已满"])
        self.assertEqual(R.ranked_reasons({"未排班": 12}, gaps), ["未排班"])
        self.assertEqual(R.ranked_reasons({"场地已满": 1, "未排班": 20}, gaps), ["场地已满"])

    def slot(self, **extra):
        return dict(
            company="C",
            department="D",
            weekday=0,
            starts_at="09:00:00",
            ends_at="09:30:00",
            valid_from="2026-11-01",
            valid_to="2026-12-31",
            enabled=1,
            **extra,
        )

    def test_exact_company_department_day_and_minutes(self):
        start = datetime(2026, 11, 16, 9)
        end = start + timedelta(minutes=30)
        self.assertTrue(R.matches(self.slot(), "C", "D", start, end))
        self.assertFalse(R.matches(self.slot(), "Other", "D", start, end))
        self.assertFalse(R.matches(self.slot(), "C", "Other", start, end))
        self.assertFalse(
            R.matches(self.slot(), "C", "D", start + timedelta(days=1), end + timedelta(days=1))
        )
        self.assertFalse(R.matches(self.slot(), "C", "D", start + timedelta(minutes=1), end))

    def test_closed_expired_and_invalid_slots(self):
        row = self.slot()
        row["enabled"] = 0
        self.assertFalse(
            R.matches(row, "C", "D", datetime(2026, 11, 16, 9), datetime(2026, 11, 16, 9, 30))
        )
        row = self.slot()
        row.update(starts_at="23:30:00", ends_at="00:30:00")
        with self.assertRaises(ValueError):
            R.slot(row)
        row.update(starts_at="09:00:00", ends_at="09:30:00", valid_to="2026-01-01")
        with self.assertRaises(ValueError):
            R.slot(row)

    def test_recurrence_stops_at_requested_count(self):
        rows = R.recurrence("2026-11-16", "2026-11-30", [0, 2, 4], "09:00", "09:30", 5)
        self.assertEqual([r["starts_at"].day for r in rows], [16, 18, 20, 23, 25])
        self.assertTrue(all(r["ends_at"] - r["starts_at"] == timedelta(minutes=30) for r in rows))

    def test_recurrence_rejects_incomplete_and_unbounded_inputs(self):
        for first, last, days, count in [
            ("2026-11-16", "2026-11-16", [1], 1),
            ("2026-11-16", "2028-01-01", [0], 1),
            ("2026-11-16", "2026-11-30", [], 1),
            ("2026-11-16", "2026-11-30", [7], 1),
            ("2026-11-16", "2026-11-30", [0], 51),
            ("2026-11-16", "2026-11-30", [0], True),
        ]:
            with self.subTest(days=days, count=count):
                with self.assertRaises(ValueError):
                    R.recurrence(first, last, days, "09:00", "09:30", count)

    def test_site_local_whole_minute_times_only(self):
        self.assertEqual(str(R.clock(timedelta(hours=9))), "09:00:00")
        for value in ("09:00:01", "09:00:00+04:00", timedelta(days=1), timedelta(seconds=-1)):
            with self.assertRaises(ValueError):
                R.clock(value)

    def test_resource_buffer_blocks_adjacent_occurrences(self):
        rows = [
            dict(starts_at=datetime(2026, 11, 16, 9), ends_at=datetime(2026, 11, 16, 9, 30)),
            dict(starts_at=datetime(2026, 11, 16, 9, 35), ends_at=datetime(2026, 11, 16, 10)),
        ]
        R.assert_distinct(rows, 5, 0)
        with self.assertRaises(ValueError):
            R.assert_distinct(rows, 5, 10)

    def test_only_identical_group_geometry_can_share(self):
        row = dict(
            rehab_group_session="G",
            company="C",
            department="D",
            therapy_type="T",
            assigned_to="U",
            room="R",
            starts_at="2026-11-16 09:00:00",
            ends_at="2026-11-16 09:30:00",
        )
        self.assertTrue(R.same_group(row, dict(row, patient="another patient")))
        for field, value in [
            ("rehab_group_session", "Other"),
            ("company", "Other"),
            ("room", "Other"),
            ("assigned_to", "Other"),
            ("starts_at", "2026-11-16 10:00:00"),
        ]:
            self.assertFalse(R.same_group(row, dict(row, **{field: value})))
        self.assertFalse(R.same_group({}, {}))


if __name__ == "__main__":
    unittest.main()
