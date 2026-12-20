from unittest import TestCase

from rehab.plan_schedule import check_line, check_order, template


class ScheduleTest(TestCase):
    def setUp(self):
        self.schedule = dict(
            period_kind="Rolling", period_days=7, period_limit=3, planned_duration=30
        )
        self.line = dict(
            schedule=self.schedule,
            sessions=6,
            starts_on="2026-12-01",
            ends_on="2026-12-14",
            review_on="2026-12-12",
        )
        self.catalog = {
            "project": {
                "duration_defaults": dict(duration_min=20, duration_max=40, planned_duration=25)
            }
        }
        self.item = dict(
            therapy_type="project",
            sessions=6,
            schedule=self.schedule,
            first=1,
            last=14,
            review_day=12,
        )
        self.body = dict(span=14, review_day=10, items=[self.item])

    def test_no_patient_content_or_invalid_offsets(self):
        self.assertEqual(template(self.body, self.catalog), self.body)
        for patch in [
            dict(patient="forbidden"),
            dict(episode="e"),
            dict(goal_ids=["g"]),
            dict(team="t"),
            dict(resource="text"),
            dict(purpose="private"),
            dict(reuse_order="o"),
            dict(therapy_type="unknown"),
            dict(first=0),
            dict(first=True),
            dict(last=15),
            dict(review_day=15),
            dict(sessions=7),
        ]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                template(dict(self.body, items=[dict(self.item, **patch)]), self.catalog)
        with self.assertRaises(ValueError):
            template(dict(self.body, assessment="private"), self.catalog)

    def test_frequency_duration_and_capacity(self):
        self.assertEqual(check_line(self.line), "滚动每 7 天最多 3 次")
        for patch in [
            dict(period_kind="Other"),
            dict(period_days=0),
            dict(period_days=367),
            dict(planned_duration=42),
            dict(period_limit=True),
            dict(notes="x"),
        ]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                template(
                    dict(self.body, items=[dict(self.item, schedule=dict(self.schedule, **patch))]),
                    self.catalog,
                )
        with self.assertRaises(ValueError):
            check_line(dict(self.line, review_on="2026-12-15"))

    def test_order_cannot_exceed_schedule_or_change_duration(self):
        item = dict(sessions=6, prescription=dict(self.schedule))
        check_order(self.line, item, 14)
        with self.assertRaises(ValueError):
            check_order(self.line, item, 7)
        for patch in [
            dict(period_kind="Calendar"),
            dict(period_days=6),
            dict(period_limit=4),
            dict(planned_duration=31),
        ]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                check_order(self.line, dict(item, prescription=dict(self.schedule, **patch)), 14)
