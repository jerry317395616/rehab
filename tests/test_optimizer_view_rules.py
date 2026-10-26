import unittest
from rehab.optimizer_view_rules import date_window,summary,timeline


class OptimizerViewTests(unittest.TestCase):
    def test_date_window_accepts_fourteen_calendar_days(self):
        self.assertEqual(date_window('2026-10-26','2026-11-08','2026-10-26'),('2026-10-26','2026-11-08'))

    def test_past_reversed_and_oversized_windows_rejected(self):
        for left,right in [('2026-10-25','2026-10-26'),('2026-10-27','2026-10-26'),('2026-10-26','2026-11-09')]:
            with self.assertRaises(ValueError):date_window(left,right,'2026-10-26')

    def test_non_iso_and_boolean_dates_rejected(self):
        for value in ('2026-1-2','2026-99-99',True,None):
            with self.assertRaises(ValueError):date_window(value,'2026-10-26','2026-10-26')

    def test_summary_deduplicates_patients_without_losing_requested_counts(self):
        r=summary([dict(patient='P',count=2),dict(patient='P',count=3)],[dict(assigned_to='T')]*5)
        self.assertEqual(r,dict(orders=2,patients=1,requested=5,arranged=5,therapists=1))

    def board(self):
        task=dict(name='a',status='Scheduled',starts_at='2026-10-26 09:00:00',ends_at='2026-10-26 09:25:00',assigned_to='T',start_minute=540,end_minute=565)
        return dict(date='2026-10-26',group_by='assigned_to',tasks=[task],rows=[dict(key='T',therapist='T',tasks=[task],shifts=[],occupied_minutes=25,shift_minutes=None)],timezone='Asia/Shanghai',now='2026-10-26 08:00:00')

    def assignment(self,day='2026-10-26',job='j0'):
        return dict(job=job,assigned_to='T',starts_at=day+' 09:15:00',ends_at=day+' 09:40:00')

    def test_preview_and_existing_occupation_have_distinct_lanes(self):
        r=timeline(self.board(),[self.assignment()]);self.assertEqual(r['rows'][0]['lanes'],2)
        self.assertEqual({t['kind'] for t in r['rows'][0]['tasks']},{'existing','proposed'})
        self.assertEqual(r['rows'][0]['proposed_minutes'],25)

    def test_assignments_from_other_days_do_not_appear_on_selected_day(self):
        r=timeline(self.board(),[self.assignment('2026-10-27')]);self.assertEqual(r['proposed'],0)

    def test_manual_adjustment_is_labelled_and_historical_original_not_repeated(self):
        r=timeline(self.board(),[self.assignment()],['j0']);self.assertEqual(r['rows'][0]['tasks'][1]['kind'],'manual')

    def test_applied_plan_shows_current_tasks_without_duplicate_preview(self):
        r=timeline(self.board(),[self.assignment()],task_names=['a'],applied=True)
        self.assertEqual(r['proposed'],0);self.assertEqual(r['rows'][0]['tasks'][0]['kind'],'current')

    def test_cancelled_and_not_completed_tasks_do_not_claim_occupation(self):
        b=self.board();b['rows'][0]['tasks'][0]['status']='Cancelled'
        r=timeline(b,[self.assignment()]);self.assertEqual(r['existing'],0)


if __name__=='__main__':unittest.main()
