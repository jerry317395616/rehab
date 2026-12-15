"""Clinical overview projection boundaries."""

import json
import unittest

from rehab.doctor_overview import assessment_point, execution_stage, schedule_fields


class DoctorOverviewTest(unittest.TestCase):
    def test_prescription_does_not_project_private_notes_or_risk_findings(self):
        raw = dict(
            period_days=1,
            period_limit=2,
            period_kind="Calendar",
            planned_duration=25,
            risk=dict(disposition="Precautions", checks=[{"finding": "private"}]),
            notes="private",
        )
        self.assertEqual(
            schedule_fields(json.dumps(raw)),
            dict(
                period_days=1,
                period_limit=2,
                period_kind="Calendar",
                planned_duration=25,
                risk_notice="Precautions",
            ),
        )
        self.assertEqual(schedule_fields("not-json"), {})
        self.assertEqual(schedule_fields({"period_limit": True, "duration_min": -10}), {})

    def test_series_are_not_comparable_across_template_and_scoring_revisions(self):
        task = dict(
            docstatus=1,
            status="Completed",
            assessment_template="Mobility",
            total_score=0,
            score_algorithm="sum",
            template_digest="v1",
            rule_context={"scope": "alpha"},
            responses=[{"score": 0}],
            assessed_at="2026-12-12",
        )
        point = assessment_point(task)
        self.assertEqual(point["total_score"], 0)
        self.assertNotIn("responses", point)
        self.assertNotIn("rule_context", point)
        self.assertEqual(
            point["series_key"], assessment_point({**task, "total_score": 9})["series_key"]
        )
        for key, change in [
            ("assessment_template", "Grip"),
            ("template_digest", "v2"),
            ("rule_context", None),
            ("score_algorithm", "other"),
        ]:
            self.assertNotEqual(
                point["series_key"], assessment_point({**task, key: change})["series_key"]
            )
        self.assertNotIn("series_key", assessment_point({**task, "template_digest": None}))

    def test_missing_or_draft_scores_never_become_zero(self):
        for task in [
            dict(docstatus=1, status="Completed"),
            dict(docstatus=0, status="Completed", total_score=0),
            dict(docstatus=1, status="Cancelled", total_score=3),
        ]:
            self.assertNotIn("total_score", assessment_point(task))

    def test_accepted_does_not_imply_running_or_finished(self):
        counts = dict(planned=4, completed=1, reserved=1)
        self.assertEqual(
            execution_stage([dict(status="Scheduled"), dict(status="Accepted")], counts), "Accepted"
        )
        self.assertEqual(execution_stage([], counts), "Reserved")
        self.assertIsNone(execution_stage([], {**counts, "reserved": 0}))
        self.assertEqual(
            execution_stage([], {**counts, "completed": 4, "reserved": 0}), "Completed"
        )
