from unittest import TestCase

from rehab.order_batch_rules import check_batch


class PrescriptionBatch(TestCase):
    def setUp(self):
        self.one = dict(
            kind="Treatment",
            therapy_type="PT",
            order_item="A",
            sessions=1,
            start_date="2026-12-21",
            end_date="2026-12-24",
        )
        self.other = dict(self.one, start_date="2026-12-24", end_date="2026-12-28")
        self.scale = dict(kind="Assessment", stage="Initial", template="scale")

    def test_different_or_adjacent(self):
        self.assertEqual(
            check_batch(
                [
                    self.one,
                    dict(self.other, start_date="2026-12-25"),
                    dict(self.one, therapy_type="OT"),
                ]
            ),
            {},
        )

    def test_same_period_does_not_silently_merge_different_risk_or_purpose(self):
        with self.assertRaisesRegex(ValueError, "第 1、2 项"):
            check_batch(
                [
                    self.one,
                    dict(
                        self.one,
                        overlap_reason="说明",
                        notes="不同",
                        prescription={"duration_min": 20},
                    ),
                ]
            )

    def test_both_endpoints_are_inclusive(self):
        for reason in (None, 42, "   ", "字" * 2001):
            with (
                self.subTest(reason=str(reason)[:4]),
                self.assertRaisesRegex(ValueError, "第 3 项"),
            ):
                check_batch([self.one, self.scale, dict(self.other, overlap_reason=reason)])
        self.assertEqual(
            check_batch([self.one, self.scale, dict(self.other, overlap_reason="依据")]), {3: [1]}
        )

    def test_same_treatment_different_order_item_still_requires_review(self):
        with self.assertRaisesRegex(ValueError, "重叠"):
            check_batch([self.one, dict(self.one, order_item="B")])
        self.assertEqual(
            check_batch(
                [
                    self.one,
                    dict(self.one, order_item="B", overlap_reason="依据"),
                    dict(self.other, overlap_reason="依据"),
                ]
            ),
            {2: [1], 3: [1, 2]},
        )

    def test_duplicate_plan_reference_blocks_even_if_interval_changed(self):
        ref = dict(plan="PLAN", line=2)
        with self.assertRaisesRegex(ValueError, "同一方案项目"):
            check_batch(
                [
                    dict(self.one, plan_ref=ref),
                    dict(self.other, plan_ref=ref, overlap_reason="依据"),
                ]
            )

    def test_duplicate_assessment_and_invalid_date(self):
        self.assertEqual(check_batch([self.scale, dict(self.scale, stage="Final")]), {})
        with self.assertRaisesRegex(ValueError, "相同量表"):
            check_batch([self.scale, self.one, self.scale])
        with self.assertRaisesRegex(ValueError, "有效期"):
            check_batch([dict(self.one, end_date="2026-11-01")])
