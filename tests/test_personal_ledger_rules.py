import unittest
from rehab.personal_ledger_rules import request


class PersonalLedgerRangeTests(unittest.TestCase):
    def test_hospital_dates_and_valid_kind(self):
        self.assertEqual(request('assessments','2026-10-01','2026-10-30','2','2026-10-30')['page'],2)
        self.assertEqual(request('reviews','2026-10-30','2026-10-30',1,'2026-10-30')['start'],'2026-10-30')

    def test_rejects_future_reverse_and_overlong_ranges(self):
        for start,end in [('2026-10-31','2026-10-31'),('2026-10-30','2026-10-29'),('2026-07-01','2026-10-30')]:
            with self.subTest(start=start,end=end),self.assertRaises(ValueError):request('nursing',start,end,1,'2026-10-30')

    def test_rejects_invalid_kind_date_and_page(self):
        for args in [('all','2026-10-01','2026-10-30',1),('reviews','2026-1-1','2026-10-30',1),('reviews','2026-W01-1','2026-10-30',1),
                     ('reviews','2026-10-01','2026-10-30',True),('reviews','2026-10-01','2026-10-30','01')]:
            with self.subTest(args=args),self.assertRaises(ValueError):request(*args,'2026-10-30')
