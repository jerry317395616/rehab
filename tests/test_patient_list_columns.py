import unittest
from rehab.patient_list_columns import schema, normalize, DEFAULTS


class PatientListColumnsTest(unittest.TestCase):
    def test_role_defaults_and_extra_choices(self):
        for mode, expected in DEFAULTS.items():
            choices = schema(mode, lambda key: True)
            self.assertEqual(normalize(None, choices), expected)
            self.assertTrue(any(item['key'] == 'sex' and not item['default'] for item in choices))

    def test_unreadable_columns_absent_but_identity_fixed(self):
        choices = schema('current', lambda key: False)
        self.assertEqual([item['key'] for item in choices], ['patient', 'encounter', 'actions'])
        self.assertEqual(normalize([], choices), ['patient', 'encounter', 'actions'])
        self.assertTrue(all(item['required'] for item in choices))

    def test_user_order_preserved_between_identity_and_actions(self):
        choices = schema('current', lambda key: True)
        self.assertEqual(normalize(['actions', 'team', 'age', 'patient', 'setting'], choices),
                         ['patient', 'encounter', 'team', 'age', 'setting', 'actions'])

    def test_revoked_preferences_are_pruned_on_restore(self):
        choices = schema('history', lambda key: key != 'followup_status')
        self.assertEqual(normalize(['patient', 'followup_status', 'episodes', 'episodes', 'unknown'], choices, False),
                         ['patient', 'encounter', 'episodes', 'actions'])

    def test_new_unknown_or_duplicate_selections_rejected(self):
        choices = schema('current', lambda key: key != 'age')
        for value in (['age'], ['team', 'team'], ['unknown'], 'patient', {'patient': True}, [1], ['team'] * 22):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize(value, choices)

    def test_bedside_location_cannot_be_hidden(self):
        choices = schema('bedside', lambda key: False)
        self.assertEqual(normalize([], choices), ['patient', 'location', 'actions'])

    def test_invalid_mode(self):
        with self.assertRaises(ValueError):
            schema('custom-unauthorized-mode', lambda key: True)
