import copy
import unittest

from rehab.treatment_signing_rules import treatment_source


def fixture():
    task = dict(name='TASK-1', status='Completed', therapy_session='SESSION-1', patient='P-1',
                company='C-1', therapy_type='T-1', rehab_order='O-1', assigned_to='therapist',
                starts_at='2026-10-27 09:00:00', ends_at='2026-10-27 10:00:00')
    session = dict(name='SESSION-1', docstatus=1, patient='P-1', company='C-1', therapy_type='T-1',
                   rehab_order='O-1', rehab_treatment_task='TASK-1', practitioner='HP-1',
                   start_date='2026-10-27', start_time='09:15:00', duration=30)
    record = dict(name='REC-1', kind='TCM', status='Submitted', docstatus=1, treatment_task='TASK-1',
                  patient='P-1', company='C-1', therapy_type='T-1', rehab_order='O-1',
                  recorded_by='therapist', content_digest='digest')
    return task, session, 'therapist', [(record, 'digest')]


class TreatmentSigningSourceTests(unittest.TestCase):
    def test_complete_consistent_source(self):
        self.assertTrue(treatment_source(*fixture(), require_tcm=True))
        task, session, practitioner, records = fixture()
        session['start_time'] = '9:15:00'  # MariaDB TIME can be returned as a timedelta.
        self.assertTrue(treatment_source(task, session, practitioner, records, True))
        task, session, practitioner, _ = fixture()
        self.assertTrue(treatment_source(task, session, practitioner, [], require_tcm=False))

    def test_task_and_session_must_match(self):
        for field, bad in [('status', 'Accepted'), ('therapy_session', ''), ('patient', 'other'),
                           ('company', 'other'), ('therapy_type', 'other'), ('rehab_order', 'other')]:
            task, session, practitioner, records = fixture()
            task[field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                treatment_source(task, session, practitioner, records, True)
        for field, bad in [('name', 'other'), ('docstatus', 2), ('rehab_treatment_task', 'other'), ('practitioner', '')]:
            task, session, practitioner, records = fixture()
            session[field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                treatment_source(task, session, practitioner, records, True)
        task, session, _, records = fixture()
        with self.assertRaises(ValueError): treatment_source(task, session, 'other', records, True)

    def test_time_window_and_duration_are_checked(self):
        for field, bad in [('start_time', '08:59:00'), ('start_time', '09:45:00'),
                           ('start_date', 'not-a-date'), ('duration', 0), ('duration', -1),
                           ('duration', 'NaN'), ('duration', 'Infinity'), ('duration', None)]:
            task, session, practitioner, records = fixture()
            session[field] = bad
            with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                treatment_source(task, session, practitioner, records, True)

    def test_specialist_record_is_required_and_unambiguous(self):
        task, session, practitioner, records = fixture()
        with self.assertRaises(ValueError): treatment_source(task, session, practitioner, [], True)
        with self.assertRaises(ValueError): treatment_source(task, session, practitioner, records * 2, True)
        for field, bad in [('patient', 'other'), ('company', 'other'), ('treatment_task', 'other'),
                           ('therapy_type', 'other'), ('rehab_order', 'other'), ('status', 'Draft'),
                           ('docstatus', 0), ('kind', 'Nursing'), ('recorded_by', 'other'), ('content_digest', 'changed')]:
            changed = copy.deepcopy(records)
            changed[0][0][field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                treatment_source(task, session, practitioner, changed, True)


if __name__ == '__main__':
    unittest.main()
