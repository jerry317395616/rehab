import unittest
from datetime import timedelta
from rehab.patient_list_outpatient_rules import compose, checkin, appointment_slot


class OutpatientListRulesTest(unittest.TestCase):
    day = '2026-11-04'

    def appointment(self, name='A1', **changes):
        return dict(name=name, patient='P1', company='Hospital', department='Rehab', appointment_date=self.day,
            status='Scheduled', appointment_time='09:30:00', duration=30, **changes)

    def encounter(self, name='V1', **changes):
        return dict(name=name, patient='P1', company='Hospital', medical_department='Rehab', encounter_date=self.day,
            status='Open', **changes)

    def test_multiple_same_day_visits_remain_distinct(self):
        result = compose([self.encounter(), self.encounter('V2')], [], self.day)
        self.assertEqual([r['source_key'] for r in result], ['pe:V1', 'pe:V2'])

    def test_no_same_patient_day_guess_for_appointment_binding(self):
        rows = compose([self.encounter()], [self.appointment()], self.day)
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[0]['appointment'])
        self.assertIsNone(rows[1]['encounter'])

    def test_explicit_native_link_composes_one_row(self):
        rows = compose([self.encounter(appointment='A1')], [self.appointment()], self.day)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['encounter'], rows[0]['appointment']), ('V1', 'A1'))

    def test_wrong_patient_company_cannot_be_joined(self):
        for key in ('patient', 'company'):
            ap = self.appointment();ap[key] = 'other'
            rows = compose([self.encounter(appointment='A1')], [ap], self.day)
            self.assertEqual(len(rows), 2)
            self.assertIsNone(rows[0]['appointment'])

    def test_inpatient_emergency_cancelled_and_other_date_excluded(self):
        for key, value in (('inpatient_record', 'IP'), ('emergency_record', 'ER'), ('docstatus', 2), ('status', 'Cancelled'), ('status', 'No Show'), ('appointment_date', '2026-11-03')):
            ap = self.appointment();ap[key] = value
            self.assertEqual(compose([], [ap], self.day), [])

    def test_sign_in_only_reflects_the_specific_appointment(self):
        self.assertEqual(checkin('Checked In')['label'], '已签到')
        self.assertEqual(checkin('Checked Out'), dict(label='已签退', group='Checked In'))
        self.assertEqual(checkin('Scheduled')['group'], 'Not Checked In')
        self.assertEqual(checkin(None)['group'], '')
        self.assertEqual(checkin('Closed')['group'], '')

    def test_native_interval_and_cross_midnight_are_exact(self):
        slot = appointment_slot(self.appointment())
        self.assertEqual((slot['label'], slot['starts_at'], slot['ends_at']), ('09:30–10:00', '2026-11-04 09:30:00', '2026-11-04 10:00:00'))
        ap = self.appointment();ap.update(appointment_time='23:45:00', duration=30)
        self.assertEqual(appointment_slot(ap)['label'], '23:45–11-05 00:15')

    def test_queue_or_bad_duration_never_become_invented_slots(self):
        ap = self.appointment(appointment_based_on_check_in=1)
        self.assertEqual(appointment_slot(ap)['state'], 'queue')
        for duration in (0, -1, None, 'nan', 'inf', 'invalid'):
            ap = self.appointment();ap['duration'] = duration
            self.assertIsNone(appointment_slot(ap)['starts_at'])

    def test_mariadb_time_timedelta_is_not_lost(self):
        ap = self.appointment();ap['appointment_time'] = timedelta(hours=9, minutes=30)
        self.assertEqual(appointment_slot(ap)['label'], '09:30–10:00')
