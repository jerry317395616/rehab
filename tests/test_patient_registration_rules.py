"""Registration boundaries for incomplete and international identity information."""
import unittest
from rehab.patient_registration_rules import age, identity_number, masked, phone_key


class PatientRegistrationRulesTest(unittest.TestCase):
    def test_identity_normalization_handles_full_width_and_whitespace(self):
        self.assertEqual(identity_number(" ａｂ １２３\u3000x "), "AB123X")

    def test_unknown_birth_date_is_not_zero_years_old(self):
        self.assertIsNone(age(None, "2026-11-13"))
        self.assertEqual(age("2026-11-13", "2026-11-13"), 0)

    def test_age_respects_birthday_and_leap_day(self):
        self.assertEqual(age("2000-11-14", "2026-11-13"), 25)
        self.assertEqual(age("2000-11-13", "2026-11-13"), 26)
        self.assertEqual(age("2024-02-29", "2025-02-28"), 0)
        self.assertEqual(age("2024-02-29", "2025-03-01"), 1)

    def test_short_identity_and_address_do_not_reveal_raw_values(self):
        self.assertEqual(masked("1234", "uid"), "***")
        self.assertNotIn("上海路123号", masked("上海路123号", "rehab_registration_address"))
        self.assertEqual(masked(None, "uid"), "")
        self.assertEqual(phone_key("＋９７１ (50) 123-4567"), "971501234567")


if __name__ == "__main__":unittest.main()
