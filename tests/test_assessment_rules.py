import copy
import unittest

from rehab.assessment_rules import (ALGORITHM, assessment_operation, build_snapshot,
    current_operation, digest, integer, problem_diagnosis, score_responses, snapshot_from_task, validate_note)


class AssessmentRulesTests(unittest.TestCase):
    def setUp(self):
        self.template = {"name": "Synthetic scale", "assessment_description": "Fixture only",
                         "scale_min": 0, "scale_max": 4,
                         "parameters": [{"assessment_parameter": "A"}, {"assessment_parameter": "B"}]}
        self.snapshot = build_snapshot(self.template)

    def response(self, a=0, b=4):
        return [{"idx": 1, "answered": 1, "score": a}, {"idx": 2, "answered": 1, "score": b}]

    def test_diagnosis_preserves_legacy_and_separates_issuer_values(self):
        self.assertEqual(problem_diagnosis({"title": "旧问题"}, True), {})
        self.assertEqual(problem_diagnosis({"rehab_diagnosis": "  ", "diagnosis_code": ""}, True), {})
        self.assertEqual(problem_diagnosis({"rehab_diagnosis": "  验收  ", "diagnosis_code": " 001 "}, True),
                         {"rehab_diagnosis": "验收", "diagnosis_code": "001"})

    def test_diagnosis_code_only_allowed_in_draft(self):
        self.assertEqual(problem_diagnosis({"diagnosis_code": "01"}, False), {"diagnosis_code": "01"})
        with self.assertRaises(ValueError):
            problem_diagnosis({"diagnosis_code": "01", "rehab_diagnosis": "  "}, True)

    def test_diagnosis_rejects_invalid_shape_and_multiline(self):
        for data in ({"rehab_diagnosis": ["x"]}, {"rehab_diagnosis": "x" * 161},
                     {"diagnosis_code": "x" * 41}, {"diagnosis_code": 1},
                     {"rehab_diagnosis": "x\ny"}, {"diagnosis_code": "a\tb"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                problem_diagnosis(data, False)

    def test_zero_is_a_valid_completed_answer(self):
        rows, total = score_responses(self.snapshot, self.response(), complete=True)
        self.assertEqual(total, 4)
        self.assertEqual(rows[0], {"idx": 1, "answered": 1, "score": 0})

    def test_partial_draft_preserves_unanswered(self):
        responses = self.response()
        responses[0] = {"idx": 1, "answered": 0, "score": None}
        rows, total = score_responses(self.snapshot, responses)
        self.assertIsNone(rows[0]["score"])
        self.assertEqual(total, 4)
        with self.assertRaises(ValueError):
            score_responses(self.snapshot, responses, complete=True)

    def test_unanswered_cannot_smuggle_a_score(self):
        responses = self.response()
        responses[0]["answered"] = 0
        with self.assertRaises(ValueError):
            score_responses(self.snapshot, responses)

    def test_scores_must_be_integer_and_in_range(self):
        for value in (-1, 5, 0.5, True, "NaN", "Infinity", None, "", "1.0", " 1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                score_responses(self.snapshot, self.response(a=value), complete=True)

    def test_negative_integer_scales_are_supported(self):
        self.template.update(scale_min=-4, scale_max=4)
        _, total = score_responses(build_snapshot(self.template), self.response(a=-2))
        self.assertEqual(total, 2)

    def test_boundary_scores_and_string_integers(self):
        _, total = score_responses(self.snapshot, self.response(a="0", b="4"), complete=True)
        self.assertEqual(total, 4)

    def test_response_order_is_canonical(self):
        rows, total = score_responses(self.snapshot, list(reversed(self.response())))
        self.assertEqual([r["idx"] for r in rows], [1, 2])
        self.assertEqual(total, 4)

    def test_all_snapshot_rows_must_be_present(self):
        for responses in ([], self.response()[:1], self.response() * 2):
            with self.assertRaises(ValueError):
                score_responses(self.snapshot, responses)

    def test_duplicate_and_unknown_indices_are_rejected(self):
        for index in (1, 3, 0, True, 2.5):
            responses = self.response()
            responses[1]["idx"] = index
            with self.subTest(index=index), self.assertRaises(ValueError):
                score_responses(self.snapshot, responses)

    def test_system_snapshot_fields_cannot_be_sent_as_answers(self):
        responses = self.response()
        responses[0]["maximum_score"] = 100
        with self.assertRaises(ValueError):
            score_responses(self.snapshot, responses)

    def test_answered_flag_is_strict(self):
        for value in ("1", "0", None, 2, 0.0):
            responses = self.response()
            responses[0]["answered"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                score_responses(self.snapshot, responses)

    def test_template_bounds_and_size_are_validated(self):
        for updates in ({"scale_min": 5}, {"scale_max": 0.5}, {"scale_min": True},
                        {"parameters": []}, {"parameters": [{}]},
                        {"parameters": self.template["parameters"] * 251}):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                build_snapshot({**self.template, **updates})

    def test_snapshot_is_independent_of_later_template_changes(self):
        before = digest(self.snapshot)
        self.template["parameters"][0]["assessment_parameter"] = "Changed"
        self.template["assessment_description"] = "Changed"
        self.template["scale_max"] = 5
        self.assertEqual(self.snapshot["parameters"][0]["parameter"], "A")
        self.assertEqual(digest(self.snapshot), before)
        self.assertNotEqual(digest(build_snapshot(self.template)), before)

    def test_parameter_order_and_description_are_versioned(self):
        before = digest(self.snapshot)
        self.template["parameters"].reverse()
        self.assertNotEqual(digest(build_snapshot(self.template)), before)
        self.template["parameters"].reverse()
        self.template["assessment_description"] = "Version 2"
        self.assertNotEqual(digest(build_snapshot(self.template)), before)

    def test_result_scores_do_not_change_template_fingerprint(self):
        task = {"assessment_template": self.snapshot["template"],
                "template_description": self.snapshot["description"], "score_algorithm": ALGORITHM,
                "scale_min": 0, "scale_max": 4, "responses": copy.deepcopy(self.snapshot["parameters"])}
        self.assertEqual(digest(snapshot_from_task(task)), digest(self.snapshot))
        task["responses"][0].update(score=4, answered=1)
        self.assertEqual(digest(snapshot_from_task(task)), digest(self.snapshot))
        task["responses"][0]["maximum_score"] = 5
        self.assertNotEqual(digest(snapshot_from_task(task)), digest(self.snapshot))

    def test_native_template_rename_does_not_change_snapshot_identity(self):
        task = {"assessment_template": "Renamed scale", "template_name_snapshot": self.snapshot["template"],
                "template_description": self.snapshot["description"], "score_algorithm": ALGORITHM,
                "scale_min": 0, "scale_max": 4, "responses": copy.deepcopy(self.snapshot["parameters"])}
        self.assertEqual(digest(snapshot_from_task(task)), digest(self.snapshot))

    def test_trusted_operation_is_restored_after_exception(self):
        self.assertIsNone(current_operation())
        with self.assertRaises(RuntimeError):
            with assessment_operation("assign"):
                self.assertEqual(current_operation(), "assign")
                with assessment_operation("submit"):
                    self.assertEqual(current_operation(), "submit")
                self.assertEqual(current_operation(), "assign")
                raise RuntimeError()
        self.assertIsNone(current_operation())

    def test_conclusion_is_required_only_at_completion(self):
        self.assertEqual(validate_note("  ", "结论"), "")
        with self.assertRaises(ValueError):
            validate_note("  ", "结论", required=True)
        self.assertEqual(validate_note(" text ", "结论", required=True), "text")

    def test_notes_have_type_and_length_limits(self):
        for value in (None, {}, 1, "x" * 11):
            with self.assertRaises(ValueError):
                validate_note(value, "备注", maximum=10)

    def test_integer_bounds_prevent_overflow(self):
        for value in (100001, -100001, "--1", [], {}, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                integer(value)


if __name__ == "__main__":
    unittest.main()
