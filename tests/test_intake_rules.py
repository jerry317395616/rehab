"""The self-service surface accepts only the advertised registration fields."""

import unittest
from rehab import intake_rules as rules


class IntakeContractTests(unittest.TestCase):
    today = "2026-12-19"
    profile = {"first_name": "示例甲", "dob": "2000-02-29", "sex": "Female"}

    def test_public_fields(self):
        self.assertEqual(rules.profile(self.profile, self.today), self.profile)
        for change in (
            dict(patient="P1"),
            dict(company="B"),
            dict(first_name="   "),
            dict(first_name="<x>"),
            dict(sex=None),
            dict(dob="2027-01-01"),
            dict(dob="2025-02-29"),
        ):
            with self.assertRaises(ValueError):
                rules.profile({**self.profile, **change}, self.today)

    def test_identity_requires_three_matches(self):
        self.assertTrue(rules.matches(self.profile, "示例甲", "Female", "2000-02-29"))
        for values in [
            ("示例乙", "Female", "2000-02-29"),
            ("示例甲", "Male", "2000-02-29"),
            ("示例甲", "Female", None),
        ]:
            self.assertFalse(rules.matches(self.profile, *values))

    def test_external_id_is_preserved(self):
        self.assertEqual(rules.identifier("0012:A-3"), "0012:A-3")
        for invalid in ("", True, "0" * 81, " ID ", "D\nX"):
            with self.assertRaises(ValueError):
                rules.identifier(invalid)

    def test_only_url_safe_tokens(self):
        self.assertTrue(rules.valid_token("_-" + "x" * 41))
        for invalid in ("", "x" * 42, "+" * 43, None, {"key": 1}):
            self.assertFalse(rules.valid_token(invalid))
