from unittest import TestCase

from rehab.plan_link_rules import line_goals, order_line


class PlanLinks(TestCase):
    def test_coverage_and_legacy(self):
        line_goals(["a", "b"], [{"goal_ids": ["a"]}, {"goal_ids": ["a", "b"]}])
        line_goals(["a"], [{"therapy_type": "legacy"}])
        for goals, rows in [
            (["a", "b"], [{"goal_ids": ["a"]}]),
            (["a"], [{"goal_ids": ["a", "b"]}]),
            (["a"], [{"goal_ids": ["a", "a"]}]),
            (["a"], [{"goal_ids": ["a"]}, {}]),
            (["a"], [{"goal_ids": "a"}]),
            (["a"], [{"goal_ids": [{}]}]),
            (["a", "a"], [{"goal_ids": ["a"]}]),
            ("a", [{"goal_ids": ["a"]}]),
        ]:
            with self.subTest(goals=goals, rows=rows), self.assertRaises(ValueError):
                line_goals(goals, rows)

    def setUp(self):
        self.ref = dict(plan="p", episode="e", modified="m", line=1)
        self.line = dict(
            therapy_type="t",
            starts_on="2026-12-01",
            ends_on="2026-12-10",
            sessions=3,
            responsible_role="Rehab Therapist",
            frequency="每日 1 次",
        )
        self.content = dict(items=[self.line])
        self.item = dict(
            therapy_type="t",
            start_date="2026-12-01",
            end_date="2026-12-10",
            sessions=3,
            execution_role="Rehab Therapist",
            prescription=dict(period_kind="Calendar", period_days=1, period_limit=1),
        )

    def test_require_stable_source_even_for_draft(self):
        self.assertEqual(
            order_line(self.content, self.ref, dict(therapy_type="t"), False), self.line
        )
        for patch in [dict(line=x) for x in [0, -1, 2, True, "1", 1.0]] + [
            dict(episode=" "),
            dict(other="x"),
        ]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                order_line(self.content, dict(self.ref, **patch), self.item, False)
        self.line["reuse_order"] = "existing"
        with self.assertRaises(ValueError):
            order_line(self.content, self.ref, self.item, False)

    def test_prescription_matches_plan(self):
        self.assertIs(order_line(self.content, self.ref, self.item, True), self.line)
        for patch in [
            dict(start_date="2026-11-30"),
            dict(end_date="2026-12-11"),
            dict(start_date="2026-12-07", end_date="2026-12-06"),
            dict(start_date=None),
            dict(sessions=True),
            dict(sessions=2),
            dict(therapy_type="other"),
            dict(execution_role="Rehab Nurse"),
            dict(prescription=dict(period_kind="Calendar", period_days=7, period_limit=1)),
        ]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                order_line(self.content, self.ref, dict(self.item, **patch), True)
