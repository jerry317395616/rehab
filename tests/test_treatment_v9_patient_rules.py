import unittest
from datetime import datetime

from rehab.treatment_v9_patient_rules import PREFIX, expiry, parse, token, token_hash


class ArrivalDelegationRules(unittest.TestCase):
    def test_authorization_is_bounded_to_one_today_appointment(self):
        now = datetime(2026, 11, 6, 9)
        args = (now, '2026-11-06 10:00:00', '2026-11-06 10:30:00')
        self.assertEqual(expiry('2026-11-06 10:30:00', *args), datetime(2026, 11, 6, 10, 30))
        for value in ('2026-11-06 09:00:00', '2026-11-06 10:30:01', '2026-11-07 10:00:00',
                      '2026-11-06T10:00:00+04:00', '', 'invalid'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                expiry(value, *args)

    def test_future_and_yesterday_tasks_cannot_receive_today_authorization(self):
        for day in (5, 7):
            with self.subTest(day=day), self.assertRaises(ValueError):
                expiry('2026-11-06 10:00:00', datetime(2026, 11, 6, 9),
                       f'2026-11-{day:02d} 10:00:00', f'2026-11-{day:02d} 10:30:00')

    def test_malformed_source_time_does_not_become_unbounded(self):
        for start, end in [('2026-11-06T10:00:00+04:00', '2026-11-06T10:30:00+04:00'),
                           ('2026-11-06 10:30:00', '2026-11-06 10:00:00')]:
            with self.subTest(start=start), self.assertRaises(ValueError):
                expiry('2026-11-06 10:15:00', datetime(2026, 11, 6, 9), start, end)

    def test_opaque_token_is_bound_to_each_source_and_contains_no_patient_data(self):
        secret, nonce = 'site-key-that-is-long-enough', 'a' * 64
        scope = ['hospital', 'pass-1', 'grant-1', 'scope-digest', '2026-11-06 10:00:00']
        value = token(secret, nonce, scope)
        self.assertEqual(parse(value), value)
        self.assertEqual(len(value), len(PREFIX) + 43)
        self.assertNotIn('hospital', value)
        self.assertEqual(len(token_hash(value)), 64)
        self.assertEqual(value, token(secret, nonce, scope))
        for index in range(len(scope)):
            altered = scope.copy(); altered[index] += '-changed'
            self.assertNotEqual(value, token(secret, nonce, altered))
        self.assertNotEqual(value, token(secret, 'b' * 64, scope))
        self.assertNotEqual(value, token(secret + '-other-site', nonce, scope))

    def test_wrong_namespace_and_guessable_or_missing_key_rejected(self):
        for value in ('patient-id', PREFIX + 'a' * 42, PREFIX + 'a' * 44, PREFIX + '/' * 43, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse(value)
        for secret, nonce in [('', 'a' * 64), ('short', 'a' * 64), ('a' * 32, 'nonce'), ('a' * 32, None)]:
            with self.subTest(secret=secret), self.assertRaises(ValueError):
                token(secret, nonce, [])


if __name__ == '__main__':
    unittest.main()
