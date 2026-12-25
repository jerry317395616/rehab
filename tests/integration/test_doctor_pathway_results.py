"""Verify the doctor's pathway summary without connecting to a site."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from rehab import doctor_pathway as pathway


class TestPathwayAssessmentResults(unittest.TestCase):
    def report(self, status, score, submitted=False, current=True):
        task = SimpleNamespace(status=status, docstatus=int(submitted))
        data = dict(name="demo", stage="Interim", status=status,
                    total_score=score, conclusion="example")
        with (
            patch.object(pathway.assessment_api, "_read_task", return_value=task),
            patch.object(pathway.physician_chart, "check_link"),
            patch.object(pathway.assessment_api, "_public_task", return_value=data),
            patch.object(pathway, "marker", return_value={"status": "Current" if current else "Old"}),
        ):
            return pathway._task("demo", object())

    def test_unsubmitted_results_are_not_scores(self):
        for status, score in (("Assigned", 0), ("In Progress", 2)):
            with self.subTest(status=status):
                report = self.report(status, score)
                self.assertEqual(report["name"], "demo")
                self.assertEqual(report["status"], status)
                self.assertIsNone(report["total_score"])
                self.assertIsNone(report["conclusion"])

    def test_current_completed_zero_is_a_score(self):
        for score in (0, 2, None):
            with self.subTest(score=score):
                report = self.report("Completed", score, submitted=True)
                self.assertEqual(report["total_score"], score)
                self.assertEqual(report["conclusion"], "example")

    def test_ineligible_records_remain_hidden(self):
        self.assertIsNone(self.report("Completed", 1))
        self.assertIsNone(self.report("Completed", 1, submitted=True, current=False))
        self.assertIsNone(self.report("Cancelled", 1))
