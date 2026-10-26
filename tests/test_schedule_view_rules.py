import unittest
from rehab.schedule_view_rules import lanes,merged_minutes,minute,reservation_count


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


if __name__=='__main__':unittest.main()
