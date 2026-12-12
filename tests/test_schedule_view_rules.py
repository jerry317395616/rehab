import unittest
from rehab.schedule_view_rules import lanes,merged_minutes,minute,reservation_count,treatment_progress


class ScheduleViewTests(unittest.TestCase):
    def task(self,name='a',start='09:00',end='09:30',status='Scheduled',session=None):
        return dict(name=name,starts_at='2026-10-26 '+start+':00',ends_at='2026-10-26 '+end+':00',status=status,therapy_session=session)

    def test_adjacent_tasks_share_lane(self):
        positions,count=lanes([self.task('b','09:30','10:00'),self.task()])
        self.assertEqual(count,1);self.assertEqual(positions,{'a':0,'b':0})

    def test_overlap_lanes_prevent_hidden_cards(self):
        positions,count=lanes([self.task(),self.task('b','09:15','09:45'),self.task('c','09:30','10:00')])
        self.assertEqual(count,2);self.assertEqual(positions['a'],positions['c']);self.assertNotEqual(positions['a'],positions['b'])

    def test_identical_times_are_deterministic(self):
        a,b=self.task('a'),self.task('b');self.assertEqual(lanes([a,b]),lanes([b,a]))

    def test_overlapping_project_qualifications_do_not_multiply_capacity(self):
        rows=[self.task('a','08:00','18:00'),self.task('b','08:00','18:00'),self.task('c','12:00','19:00')]
        self.assertEqual(merged_minutes(rows,'2026-10-26'),660)

    def test_day_clipping(self):
        self.assertEqual(minute('2026-10-25 23:00:00','2026-10-26'),0)
        self.assertEqual(minute('2026-10-27 01:00:00','2026-10-26'),1440)

    def test_active_and_completed_reservations_count_once(self):
        tasks=[self.task('a',session='S'),self.task('b',status='Completed',session='T')]
        sessions=[dict(name='S',docstatus=0,rehab_treatment_task='a'),dict(name='T',docstatus=1,rehab_treatment_task='b')]
        self.assertEqual(reservation_count(tasks,sessions,6),dict(planned=6,used=2,remaining=4))

    def test_session_without_task_still_consumes_one_occurrence(self):
        self.assertEqual(reservation_count([self.task()],[dict(name='S',docstatus=1,rehab_treatment_task=None)],6)['used'],2)

    def test_cancelled_and_not_completed_reservations_release_capacity(self):
        tasks=[self.task('a',status='Cancelled'),self.task('b',status='Not Completed')]
        self.assertEqual(reservation_count(tasks,[dict(name='S',docstatus=2,rehab_treatment_task=None)],6)['remaining'],6)

    def test_completed_without_submitted_session_is_not_a_trusted_budget(self):
        with self.assertRaises(ValueError):reservation_count([self.task(status='Completed')],[],6)
        with self.assertRaises(ValueError):reservation_count([self.task(status='Completed',session='S')],[dict(name='S',docstatus=0,rehab_treatment_task='a')],6)

    def test_duplicate_sessions_require_reconciliation(self):
        with self.assertRaises(ValueError):reservation_count([self.task()],[dict(name='S',docstatus=1,rehab_treatment_task='a'),dict(name='T',docstatus=1,rehab_treatment_task='a')],6)

    def test_legacy_forward_session_reference_deduplicates(self):
        self.assertEqual(reservation_count([self.task(session='S')],[dict(name='S',docstatus=1,rehab_treatment_task=None)],6)['used'],1)

    def test_legacy_forward_reference_does_not_count_a_draft_twice(self):
        result = treatment_progress([self.task(session='S')], [dict(name='S', docstatus=0)], 3)
        self.assertEqual(result, dict(planned=3, completed=0, reserved=1, used=1, remaining=2))

    def test_disagreeing_task_links_cannot_create_a_completion(self):
        with self.assertRaises(ValueError):
            treatment_progress([self.task(session='D1')], [
                dict(name='D1', docstatus=0), dict(name='D2', docstatus=0, rehab_treatment_task='a')], 3)
        with self.assertRaises(ValueError):
            treatment_progress([self.task(status='Completed', session='S')], [
                dict(name='S', docstatus=1, rehab_treatment_task='b')], 3)

    def test_one_session_cannot_complete_two_tasks(self):
        tasks = [self.task(name, status='Completed', session='S') for name in ('a', 'b')]
        with self.assertRaises(ValueError):
            treatment_progress(tasks, [dict(name='S', docstatus=1)], 3)

    def test_duplicate_rows_are_not_trusted(self):
        with self.assertRaises(ValueError):
            treatment_progress([self.task(), self.task()], [], 2)
        with self.assertRaises(ValueError):
            treatment_progress([], [dict(name='S', docstatus=1)] * 2, 2)

    def test_mixed_reservations_completed_and_cancelled_records(self):
        tasks = [self.task(status='Completed', session='S'), self.task('b'), self.task('c', status='Cancelled')]
        sessions = [dict(name='S', docstatus=1, rehab_treatment_task='a'),
                    dict(name='B', docstatus=0, rehab_treatment_task='b'),
                    dict(name='C', docstatus=2), dict(name='D', docstatus=1)]
        result = treatment_progress(tasks, sessions, 5)
        self.assertEqual(result, dict(planned=5, completed=2, reserved=1, used=3, remaining=2))


if __name__=='__main__':unittest.main()
