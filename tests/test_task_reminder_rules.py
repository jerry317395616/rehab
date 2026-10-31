import unittest
from datetime import date, datetime

from rehab.task_reminder_rules import fingerprint, recipients


class TaskReminderRulesTests(unittest.TestCase):
    def test_screening_hint_only_tracks_recipient_and_status(self):
        value=dict(recipient='doctor',status='New',patient='private',review_note='private')
        before=fingerprint('Rehab Screening Case',value)
        self.assertEqual(recipients(None,before),('doctor',))
        self.assertEqual(recipients(before,fingerprint('Rehab Screening Case',{**value,'status':'Confirmed'})),('doctor',))
        self.assertEqual(before,fingerprint('Rehab Screening Case',{**value,'patient':'other','review_note':'other'}))
        self.assertNotIn('private',repr(before))

    def assessment(self, **kw):
        return dict(assigned_to=kw.get('user', 'therapist'), assigned_role='Rehab Therapist',
                    status=kw.get('status', 'Assigned'), docstatus=0, due_date=kw.get('due', date(2026, 10, 27)))

    def test_only_relevant_changes_notify_the_assignees(self):
        old = fingerprint('Rehab Assessment Task', self.assessment())
        self.assertEqual(recipients(old, old), ())
        new = fingerprint('Rehab Assessment Task', self.assessment(user='new'))
        self.assertEqual(recipients(old, new), ('new', 'therapist'))
        self.assertEqual(recipients(None, old), ('therapist',))
        self.assertEqual(recipients(old, None), ())

    def test_patient_and_notes_are_not_in_hint_or_fingerprint(self):
        task = self.assessment(); task.update(patient='private', clinical_notes='private')
        first = fingerprint('Rehab Assessment Task', task)
        task.update(patient='other', clinical_notes='other')
        self.assertEqual(first, fingerprint('Rehab Assessment Task', task))
        self.assertNotIn('private', repr(first))

    def test_status_date_role_and_assignment_changes_are_distinct(self):
        value = self.assessment(); before = fingerprint('Rehab Assessment Task', value)
        for field, new in [('status', 'Completed'), ('docstatus', 1), ('due_date', date(2026, 10, 28)),
                           ('assigned_role', 'Rehab Nurse'), ('assigned_to', 'another')]:
            changed = {**value, field: new}
            with self.subTest(field=field):
                self.assertNotEqual(before, fingerprint('Rehab Assessment Task', changed))

    def test_dates_from_mariadb_and_strings_match(self):
        task = dict(assigned_to='a', status='Scheduled', docstatus=0,
                    starts_at=datetime(2026, 10, 27, 9), ends_at=datetime(2026, 10, 27, 10))
        stored = {**task, 'starts_at': '2026-10-27 09:00:00', 'ends_at': '2026-10-27 10:00:00'}
        self.assertEqual(fingerprint('Rehab Treatment Task', task), fingerprint('Rehab Treatment Task', stored))

    def test_nursing_assignment_status_due_and_execution_changes_are_targeted(self):
        task = dict(assigned_to='nurse-a', status='Assigned', docstatus=0, due_at=datetime(2026, 10, 27, 9), requires_execution=1)
        before = fingerprint('Rehab Nursing Task', task)
        self.assertEqual(recipients(None, before), ('nurse-a',))
        for field, value in [('status','Verified'), ('due_at',datetime(2026,10,27,10)), ('requires_execution',0)]:
            after = fingerprint('Rehab Nursing Task', {**task, field:value})
            self.assertEqual(recipients(before, after), ('nurse-a',))
        after = fingerprint('Rehab Nursing Task', {**task, 'assigned_to':'nurse-b'})
        self.assertEqual(recipients(before, after), ('nurse-a','nurse-b'))
        task['patient']='private'
        self.assertNotIn('private',repr(fingerprint('Rehab Nursing Task',task)))

    def test_no_guest_broadcast_and_unknown_type_fails(self):
        guest = fingerprint('Rehab Assessment Task', self.assessment(user='Guest'))
        self.assertEqual(recipients(None, guest), ())
        with self.assertRaises(ValueError):fingerprint('Patient', {})

    def test_followup_assignment_and_state_changes_notify_only_the_assignees(self):
        task = dict(assigned_to='nurse-a', assigned_role='Rehab Nurse', status='Pending', docstatus=0, due_on=date(2026, 10, 27), patient='private')
        before = fingerprint('Rehab Followup Task', task)
        self.assertNotIn('private', repr(before))
        self.assertEqual(recipients(None, before), ('nurse-a',))
        self.assertEqual(recipients(before, fingerprint('Rehab Followup Task', {**task, 'assigned_to':'nurse-b'})), ('nurse-a', 'nurse-b'))
        for field, value in [('status', 'Completed'), ('due_on', date(2026, 10, 28)), ('assigned_role', 'Rehab Physician')]:
            with self.subTest(field=field):
                self.assertEqual(recipients(before, fingerprint('Rehab Followup Task', {**task, field:value})), ('nurse-a',))
