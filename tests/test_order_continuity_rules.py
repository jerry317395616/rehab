from datetime import date, datetime, timedelta
from unittest import TestCase

from rehab.order_continuity_rules import attention, earliest, validate_change


class OrderContinuityTests(TestCase):
    day = date(2026, 12, 31)
    next_day = date(2027, 1, 1)
    source = dict(therapy_type="PT", order_item="YZ", care_setting="Bedside")
    item = dict(
        source,
        order_term="Long Term",
        start_date="2027-01-01",
        continuation=dict(reason="训练安排改变"),
    )

    def test_renewal_excludes_last_day_and_past_dates(self):
        self.assertEqual(earliest("renew", self.day, self.day, None), self.next_day)
        self.assertEqual(earliest("renew", self.day, self.day - timedelta(days=6), None), self.day)
        with self.assertRaises(ValueError):
            earliest("renew", self.day, self.day, datetime(2027, 1, 3, 0, 0))

    def test_no_stop_only_draft(self):
        self.assertIsNone(earliest("adjust", self.day, self.day, None))
        validate_change(self.item, self.source, None, False)
        with self.assertRaisesRegex(ValueError, "停止"):
            validate_change(self.item, self.source, None, True)

    def test_adjustment_cannot_start_on_stop_day(self):
        for hour in (0, 12, 23):
            allowed = earliest("adjust", self.day, self.next_day, datetime(2026, 12, 31, hour, 0))
            self.assertEqual(allowed, self.next_day)
            with self.assertRaises(ValueError):
                validate_change(
                    dict(self.item, start_date=str(self.day)), self.source, allowed, True
                )
            validate_change(self.item, self.source, allowed, True)

    def test_source_constraints(self):
        for field, value in dict(
            therapy_type="X",
            order_item="Y",
            care_setting="Inpatient",
            order_term="Temporary",
            assigned_therapist="legacy",
            reuse_order="R",
            continuation={"reason": "  "},
            plan_ref={},
        ).items():
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_change(
                    dict(self.item, **{field: value}), self.source, self.next_day, False
                )

    def test_calendar_attention_and_closed_rows(self):
        row = dict(
            order_term="Long Term", status="Authorized", order_items=[dict(end_date=str(self.day))]
        )
        for delta, expected in ((4, []), (3, ["3 天后到期"]), (0, ["今日到期"]), (-1, ["已过期"])):
            self.assertEqual(attention(row, self.day - timedelta(days=delta)), expected)
        for fields in (
            dict(execution_stage="Completed"),
            dict(stop_state="Stopped"),
            dict(status="Cancelled"),
        ):
            self.assertEqual(attention(dict(row, **fields), self.day), [])
        self.assertEqual(
            attention(dict(row, execution_stage="Interrupted"), self.day), ["治疗中断", "今日到期"]
        )
        self.assertEqual(attention(dict(row, stop_state="Scheduled"), self.day), ["已登记停嘱"])
        self.assertEqual(attention(dict(row, status="Rejected"), self.day), ["退回待处理"])
