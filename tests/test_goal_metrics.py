from unittest import TestCase

from rehab.goal_metrics import metric, progress


class MetricTests(TestCase):
    def setUp(self):
        self.values = dict(label="测试指标", unit="米", baseline=0, target=50)

    def test_clamped_ratio_is_not_a_clinical_verdict(self):
        self.assertIsNone(progress(None, None))
        with self.assertRaises(ValueError):
            progress(None, 0)
        for actual, expected in [(-4, 0), (0, 0), (12.5, 25), (49.999, 99), (50, 100), (60, 100)]:
            self.assertEqual(progress(self.values, actual), expected)
        downward = dict(self.values, baseline=10, target=0)
        for actual, expected in [(12, 0), (10, 0), (6, 40), (0, 100), (-1, 100)]:
            self.assertEqual(progress(downward, actual), expected)
        self.assertEqual(progress(dict(self.values, baseline=0.1, target=0.3), 0.2), 50)

    def test_only_defined_units_and_finite_values(self):
        self.assertEqual(metric(self.values), self.values)
        for change in [
            dict(label=" "),
            dict(target=0),
            dict(baseline=None),
            dict(unit=""),
            dict(target=True),
            dict(target="5"),
            dict(extra="x"),
            dict(baseline=1e-7),
        ]:
            with self.assertRaises(ValueError):
                metric(dict(self.values, **change))
        for invalid in [None, False, "0", float("inf"), float("nan"), [], 10**12]:
            with self.assertRaises(ValueError):
                progress(self.values, invalid)
