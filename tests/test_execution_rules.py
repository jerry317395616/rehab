from datetime import datetime,timedelta
import unittest
from rehab.execution_rules import start_availability,start_window,end_values,interval_matches,join_clinical_notices
from rehab.treatment_workstation_rules import state,tab_matches

class ExecutionRulesTests(unittest.TestCase):
    def test_end_notices_keep_complete_overrun_and_late_entry_messages(self):
        overrun = '实际结束超出排定时段，须复核执行偏差；原始时间保留。'
        recorded = '本人补录实际结束时间；实际发生与录入时间分别保留，须按院内规则复核。'
        self.assertEqual(join_clinical_notices([]), '')
        self.assertEqual(join_clinical_notices([recorded]), recorded)
        self.assertEqual(join_clinical_notices([overrun, recorded]), overrun + recorded)

    def test_notices_keep_boundaries_between_unpunctuated_warnings(self):
        notices = ['须复核', ' ', '请核对！', '查看原因；', '另有偏差。']
        self.assertEqual(join_clinical_notices(notices), '须复核；请核对！查看原因；另有偏差。')

    def test_start_is_current_site_time_inside_accepted_slot(self):
        task=dict(starts_at='2026-11-04 09:00',ends_at='2026-11-04 09:30',accepted_at='2026-11-04 09:01')
        start_window(task,datetime(2026,11,4,9,2))
        for at in (datetime(2026,11,4,8,59),datetime(2026,11,4,9,0),datetime(2026,11,4,9,30)):
            with self.assertRaises(ValueError):start_window(task,at)

    def test_start_availability_reports_next_hospital_time_boundary(self):
        task = dict(starts_at='2026-11-04 09:00', ends_at='2026-11-04 09:30', accepted_at='2026-11-04 08:55')
        early = start_availability(task, datetime(2026, 11, 4, 8, 59, 59, 999500))
        self.assertIn('09:00:00', early['reason'])
        self.assertEqual(early['refresh_after_ms'], 1)
        self.assertEqual(start_availability(task, datetime(2026, 11, 4, 9)), {'refresh_after_ms': 1800000})
        with self.assertRaisesRegex(ValueError, '已于.*结束'):
            start_window(task, datetime(2026, 11, 4, 9, 30))

    def test_actual_amount_result_and_reaction_are_not_implied_by_the_plan(self):
        self.assertEqual(end_values('2','组','完成两组','可耐受'),(2.0,'组','完成两组','可耐受'))
        for args in [('', '组','结果','反应'),('nan','组','结果','反应'),(-1,'组','结果','反应'),(0,'组','结果','反应'),(1,'','结果','反应'),(1,'组','','反应'),(1,'组','结果','')]:
            with self.assertRaises(ValueError):end_values(*args)
        self.assertEqual(end_values(0,'次','因不适中断并交接','不适',True)[0],0)

    def test_running_and_ended_never_equal_receipt_or_signed_completion(self):
        self.assertEqual(state('Accepted'),('accepted','待执行'))
        self.assertEqual(state('Accepted','Running'),('running','执行中'))
        self.assertFalse(tab_matches('Accepted','running','Ended'))
        self.assertTrue(tab_matches('Accepted','unfinished','Interrupted'))
        self.assertEqual(state('Completed','Ended'),('completed','已完成'))

    def test_fractional_native_minutes_recover_the_same_actual_seconds(self):
        start=datetime(2026,11,4,9,0,2,123456);end=start+timedelta(minutes=5,seconds=37,microseconds=234567)
        minutes=round((end-start).total_seconds()/60,9)
        stored_end=start+timedelta(minutes=minutes)
        run=dict(status='Ended',actual_start=start,actual_end=end)
        self.assertTrue(interval_matches(run,start,stored_end))
        self.assertFalse(interval_matches(run,start,end+timedelta(seconds=1)))
        self.assertFalse(interval_matches(dict(run,status='Running'),start,end))
