import json
import unittest
from types import SimpleNamespace
from datetime import datetime

from rehab.treatment_v9_scheduling_rules import (
    appointment_signature, arrival_time, arrival_transition, expand_rows, mask_name, preferences, prior_arrival,
)


class SchedulingRules(unittest.TestCase):
    def test_rebooking_requires_a_previous_matching_identity_and_time(self):
        first = dict(name='task', starts_at='2026-12-24 09:10', patient='A', room='room')
        second = dict(first, starts_at='2026-12-24 11:00')
        ledger = dict(source_signature=appointment_signature(first), recorded_at='2026-12-24 09:05:00')
        def version(name, action, data, time):
            return SimpleNamespace(name=name, action=action, source_json=json.dumps(data),
                                   recorded_at='2026-12-24 ' + time)
        a = version('a', 'Created', first, '08:00')
        b = version('b', 'Rescheduled', second, '09:45')
        c = version('c', 'Transferred', first, '10:00')
        self.assertTrue(prior_arrival(ledger, [a, b]))
        self.assertTrue(prior_arrival(dict(ledger, booking='a'), [a, b, c]))
        self.assertFalse(prior_arrival(dict(ledger, booking='c'), [a, b, c]))
        self.assertFalse(prior_arrival(dict(ledger, recorded_at='2026-12-24 09:50'), [a, b]))
        self.assertFalse(prior_arrival(dict(ledger, recorded_at='2026-12-24 07:50'), [a, b]))
        self.assertFalse(prior_arrival(dict(ledger, source_signature=appointment_signature(dict(first, patient='B'))), [a, b]))
        self.assertFalse(prior_arrival(ledger, [a]))
        self.assertFalse(prior_arrival(ledger, []))
        b.action = 'Cancelled'
        self.assertFalse(prior_arrival(ledger, [a, b]))

    def test_periodic_occurrences_have_independent_dates(self):
        rows = expand_rows({'row': {'rehab_order': 'ORDER', 'assigned_to': 'therapist',
                                  'starts_at': '2026-11-06 10:00:00', 'ends_at': '2026-11-06 10:30:00', 'room': 'ROOM'},
                            'repeat': {'count': 3, 'interval_days': 2}})
        self.assertEqual([r['starts_at'][:10] for r in rows], ['2026-11-06', '2026-11-08', '2026-11-10'])
        rows[1]['room'] = 'OTHER'
        self.assertEqual(rows[0]['room'], 'ROOM')

    def test_native_appointment_cannot_be_reused_for_periodic_series(self):
        with self.assertRaisesRegex(ValueError, '原生预约'):
            expand_rows({'row': {'native_appointment': 'APPT'}, 'repeat': {'count': 2}})

    def test_boolean_and_unbounded_recurrence_are_rejected(self):
        for value in (True, 0, 31, '3'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                expand_rows({'row': {}, 'repeat': {'count': value}})

    def test_personal_preferences_cannot_contain_clinical_override(self):
        for name in ('ignore_conflicts', 'clinical_interval', 'qualified', 'risk_acknowledged'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                preferences({name: True})

    def test_display_window_is_bounded(self):
        with self.assertRaises(ValueError):
            preferences({'start_hour': 20, 'end_hour': 8})
        self.assertEqual(preferences({'view':'patient','start_hour':0,'end_hour':24})['view'], 'patient')


class ArrivalRules(unittest.TestCase):
    def test_requeue_only_follows_actual_missed_call(self):
        self.assertEqual(arrival_transition('Called', 'checkin_miss'), 'Missed')
        self.assertEqual(arrival_transition('Missed', 'checkin_requeue'), 'Waiting')
        for status in ('Not Arrived', 'Waiting', 'Present', 'Cancelled'):
            with self.subTest(status=status), self.assertRaises(ValueError):
                arrival_transition(status, 'checkin_requeue')

    def test_repeated_call_does_not_advance_to_treatment(self):
        self.assertEqual(arrival_transition('Called', 'checkin_call'), 'Called')
        self.assertEqual(arrival_transition('Called', 'checkin_present'), 'Present')
        with self.assertRaises(ValueError):
            arrival_transition('Waiting', 'execution_start')

    def test_cancellation_does_not_become_unperformed_treatment(self):
        self.assertEqual(arrival_transition('Present', 'checkin_cancel'), 'Cancelled')
        with self.assertRaises(ValueError):
            arrival_transition('Cancelled', 'not_completed')

    def test_actual_arrival_retains_real_day_and_disallows_future(self):
        clock = datetime(2026, 11, 6, 12)
        self.assertEqual(arrival_time('2026-11-06 11:00:00', clock, '2026-11-06'), datetime(2026, 11, 6, 11))
        for value in ('2026-11-07 01:00:00', '2026-11-06 12:01:00', '2026-11-06T10:00:00+04:00', 'bad'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                arrival_time(value, clock, '2026-11-06')

    def test_public_name_never_contains_full_name(self):
        for name in ('张三', '欧阳明', '赵', 'Alexander'):
            self.assertNotEqual(mask_name(name), name)
            self.assertTrue(mask_name(name).startswith(name[0]))
        self.assertEqual(mask_name(''), '候诊患者')


if __name__ == '__main__':
    unittest.main()
