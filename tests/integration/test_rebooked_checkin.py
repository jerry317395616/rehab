"""In-memory regression of the check-in command. No site or patient writes."""
import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from rehab import execution_api, treatment_v9_checkin as ci


class TestRebookedCheckin(unittest.TestCase):
    def setUp(self):
        self.task = frappe._dict(name='task', patient='p', company='clinic', rehab_order='order',
                                 assigned_to='staff', status='Scheduled', starts_at='2026-12-24 11:00:00',
                                 ends_at='2026-12-24 11:10:00', modified='2026-12-24 09:45:00')
        before = dict(self.task, starts_at='2026-12-24 09:10:00', ends_at='2026-12-24 09:20:00')
        self.history = [
            frappe._dict(name='old', action='Created', source_json=json.dumps(before),
                         recorded_at='2026-12-24 08:15:00'),
            frappe._dict(name='new', action='Rescheduled', source_json=json.dumps(self.task),
                         recorded_at=self.task.modified),
        ]
        self.previous = dict(queue_number='old-queue', calls=2, last_called_at='2026-12-24 09:07:00',
                             actual_at='2026-12-24 09:05:00', recorded_at='2026-12-24 09:05:01',
                             source_signature=ci.appointment_signature(before))
        self.ledger = frappe._dict(name='ledger', status='Called', modified='2026-12-24 09:07:01',
                                   content_json=json.dumps(self.previous), content_digest='old-digest')
        self.data = dict(task='task', expected_modified=self.task.modified, patient_id='p',
                         patient_name='fake', method='Manual', identity_confirmed=True,
                         reason='fixture', actual_at='2026-12-24 10:55:00')
        def reject(message, *args, **kwargs):
            raise ValueError(message)
        def mock(target, key, result=None):
            p = patch.object(target, key, return_value=result)
            self.addCleanup(p.stop)
            return p.start()
        api = mock(ci, 'frappe')
        api.throw.side_effect = reject
        api.session.user = self.task.assigned_to
        mock(ci, 'operator')
        mock(ci, 'task_context', (self.task, None, 'visit'))
        self.ready = mock(ci, '_ready')
        mock(ci, '_booking', self.history)
        mock(ci, '_ledger', self.ledger)
        self.native = mock(ci, '_native')
        mock(ci, 'now_datetime', datetime(2026, 12, 24, 10, 56))
        self.execution = mock(execution_api, 'by_task')
        mock(ci.S.V.P, 'patient_doc', SimpleNamespace(patient_name='fake'))
        mock(ci.S, 'public', {})
        mock(ci.S, 'refs_for', [])
        self.save = mock(ci.S, 'save')
        self.create = mock(ci.S, 'create')

    def test_only_one_new_queue_and_no_clinical_change(self):
        self.assertEqual(ci.state(self.task)['status'], 'Stale')
        self.assertTrue(ci.arrival_preflight('task')['allowed'])
        result, _, _ = ci.command('checkin_arrive', self.data, 'one')
        self.assertEqual(result['arrival']['status'], 'Waiting')
        self.assertFalse(result['clinical_execution_changed'] or result['billing_created'])
        content = json.loads(self.ledger.content_json)
        self.assertEqual(content['actual_at'], self.data['actual_at'])
        self.assertEqual(content['booking'], 'new')
        self.assertNotEqual(content['queue_number'], 'old-queue')
        self.assertEqual(content['calls'], 0)
        self.assertNotIn('last_called_at', content)
        self.assertEqual(content['events'][0]['previous_digest'], 'old-digest')
        replay, _, _ = ci.command('checkin_arrive', self.data, 'two')
        self.assertTrue(replay['reused'])
        self.assertEqual(replay['arrival']['queue_number'], content['queue_number'])
        self.save.assert_called_once()
        self.create.assert_not_called()

    def test_rebooking_requires_fresh_arrival_then_allows_queue_only(self):
        with self.assertRaisesRegex(ValueError, '当前候诊状态'):
            ci.queue_preflight('task')
        ci.command('checkin_arrive', self.data, 'arrive')
        with self.assertRaisesRegex(ValueError, '已有的签到'):
            ci.arrival_preflight('task')
        for status, expected in (
            ('Waiting', ['checkin_call', 'checkin_present']),
            ('Called', ['checkin_call', 'checkin_present', 'checkin_miss']),
            ('Missed', ['checkin_requeue']),
        ):
            self.ledger.status = status
            self.assertEqual(ci.queue_preflight('task')['actions'], expected)
        for status in ('Present', 'Cancelled'):
            self.ledger.status = status
            with self.assertRaisesRegex(ValueError, '当前候诊状态'):
                ci.queue_preflight('task')
        self.save.assert_called_once()
        self.create.assert_not_called()

    def test_queue_requires_valid_task_window_and_no_execution(self):
        ci.command('checkin_arrive', self.data, 'arrive')
        self.execution.return_value = True
        with self.assertRaisesRegex(ValueError, '已有实际执行'):
            ci.queue_preflight('task')
        self.execution.return_value = None
        self.ready.side_effect = ValueError('window')
        with self.assertRaisesRegex(ValueError, 'window'):
            ci.queue_preflight('task')
        self.save.assert_called_once()

    def test_rejects_mismatch_old_time_execution_and_native_arrival(self):
        for change in (dict(patient_id='another'), dict(identity_confirmed=False),
                       dict(actual_at=self.previous['actual_at'])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                ci.command('checkin_arrive', dict(self.data, **change), 'bad')
        self.execution.return_value = True
        with self.assertRaises(ValueError):
            ci.arrival_preflight('task')
        self.execution.return_value = None
        self.native.return_value = True
        with self.assertRaises(ValueError):
            ci.command('checkin_arrive', self.data, 'native')
        self.native.return_value = None
        self.ledger.status = 'Cancelled'
        with self.assertRaises(ValueError):
            ci.command('checkin_arrive', self.data, 'cancelled')
        self.save.assert_not_called()
        self.create.assert_not_called()

    def test_ended_window_does_not_enter_replacement(self):
        self.ready.side_effect = ValueError('window')
        with self.assertRaisesRegex(ValueError, 'window'):
            ci.command('checkin_arrive', self.data, 'late')
        self.save.assert_not_called()

    def close_task(self, status='Completed', action='Completed'):
        self.task.status = status
        self.history.append(frappe._dict(name='closed', action=action,
                                         source_json=self.history[-1].source_json,
                                         recorded_at='2026-12-24 11:25:00'))

    def test_receipt_retains_last_arrival_after_completion_without_rewriting_it(self):
        ci.command('checkin_arrive', self.data, 'arrive')
        original = self.ledger.content_json
        self.close_task()
        receipt = ci.state(self.task)
        self.assertEqual(receipt['status'], 'Waiting')
        self.assertIn('历史记录', receipt['label'])
        self.assertEqual(receipt['actual_at'], self.data['actual_at'])
        self.assertEqual(self.ledger.content_json, original)
        self.save.assert_called_once()
        self.create.assert_not_called()
        self.execution.return_value = True
        with self.assertRaisesRegex(ValueError, '已有实际执行'):
            ci.queue_preflight('task')

    def test_completion_never_masks_a_later_revision_or_cancel(self):
        ci.command('checkin_arrive', self.data, 'arrive')
        self.history.append(frappe._dict(name='away', action='Rescheduled',
                                         source_json=self.history[0].source_json,
                                         recorded_at='2026-12-24 10:57:00'))
        self.history.append(frappe._dict(name='back', action='Rescheduled',
                                         source_json=self.history[1].source_json,
                                         recorded_at='2026-12-24 10:58:00'))
        self.close_task()
        original = json.loads(self.ledger.content_json)
        for action in ('Rescheduled', 'Transferred', 'Cancelled'):
            self.history[-2].action = action
            for booking in ('new', None):
                with self.subTest(action=action, booking=booking):
                    self.ledger.content_json = json.dumps(dict(original, booking=booking))
                    self.assertEqual(ci.state(self.task)['status'], 'Stale')
        self.history.pop()
        self.task.status = 'Cancelled'
        self.assertEqual(ci.state(self.task)['status'], 'Stale')

    def test_closed_receipt_rejects_inconsistent_evidence(self):
        ci.command('checkin_arrive', self.data, 'arrive')
        self.close_task()
        self.task.assigned_to = 'different'
        self.assertEqual(ci.state(self.task)['status'], 'Stale')
        self.task.assigned_to = 'staff'
        self.task.status = 'Scheduled'
        self.assertEqual(ci.state(self.task)['status'], 'Stale')
        self.task.status = 'Completed'
        self.history[-1].source_json = self.history[0].source_json
        self.assertEqual(ci.state(self.task)['status'], 'Stale')
        self.history[:] = self.history[-1:]
        self.assertEqual(ci.state(self.task)['status'], 'Stale')

    def test_legacy_receipt_checks_last_move_before_closure(self):
        self.ledger.content_json = json.dumps(dict(self.previous,
            source_signature=ci.appointment_signature(self.task), recorded_at='2026-12-24 10:56:00'))
        self.close_task('Not Completed', 'NotCompleted')
        self.assertEqual(ci.state(self.task)['status'], 'Called')
        self.history[-2].recorded_at = '2026-12-24 10:59:00'
        self.assertEqual(ci.state(self.task)['status'], 'Stale')
