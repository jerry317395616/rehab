from datetime import datetime
import unittest
from rehab.nursing_workload_rules import aggregate, period_key


class NursingWorkloadRulesTests(unittest.TestCase):
    def test_iso_week_crosses_calendar_year_correctly(self):
        self.assertEqual(period_key(datetime(2021,1,1,9), 'week'), '2020-W53')
        self.assertEqual(period_key(datetime(2021,1,4,9), 'week'), '2021-W01')
        self.assertEqual(period_key('2024-02-29 10:00:00', 'day'), '2024-02-29')

    def test_selected_dimensions_and_source_counts(self):
        rows=[{'completed_at':datetime(2026,10,28,8),'completed_by':'nurse-a','therapy_type':'T1'},
              {'completed_at':datetime(2026,10,28,10),'completed_by':'nurse-a','therapy_type':'T1'},
              {'completed_at':datetime(2026,10,28,10),'completed_by':'nurse-b','therapy_type':'T2'}]
        self.assertEqual(aggregate(rows,['completed_by','therapy_type'],'month'),[
            {'period':'2026-10','completed_by':'nurse-a','therapy_type':'T1','completed':2},
            {'period':'2026-10','completed_by':'nurse-b','therapy_type':'T2','completed':1}])

    def test_result_limit_rejects_instead_of_returning_partial_groups(self):
        rows=[{'completed_at':datetime(2026,10,28,8),'completed_by':str(i)} for i in range(3)]
        with self.assertRaises(ValueError):aggregate(rows,['completed_by'],'day',maximum=2)


if __name__ == '__main__':unittest.main()
