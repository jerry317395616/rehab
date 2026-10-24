from datetime import datetime,timezone
import unittest
from rehab.clinical_time_rules import validate_chronology


class ClinicalChronologyTests(unittest.TestCase):
    def evidence(self):return dict(submitted_at='2026-10-24 07:00:00',reviewed_at='2026-10-24 08:00:00',signed_at='2026-10-24 09:00:00',start_date='2026-10-24',end_date='2026-10-25')
    def test_signature_precedes_execution(self):
        validate_chronology(self.evidence(),'2026-10-24 12:00:00','2026-10-24 09:00:00')
        with self.assertRaisesRegex(ValueError,'早于'):validate_chronology(self.evidence(),'2026-10-24 12:00:00','2026-10-24 08:59:59')
    def test_future_or_reversed_signature_evidence_is_rejected(self):
        for change in ({'reviewed_at':'2026-10-24 06:00:00'},{'signed_at':'2026-10-24 07:30:00'},{'signed_at':'2026-10-24 13:00:00'}):
            with self.subTest(change=change),self.assertRaises(ValueError):validate_chronology({**self.evidence(),**change},'2026-10-24 12:00:00')
    def test_actual_execution_date_is_in_the_signed_period(self):
        with self.assertRaisesRegex(ValueError,'有效日期'):validate_chronology(self.evidence(),'2026-10-27 12:00:00','2026-10-26 10:00:00')
    def test_mixed_timezones_and_missing_timestamps_fail_closed(self):
        for change in ({'signed_at':datetime(2026,10,24,9,tzinfo=timezone.utc)},{'signed_at':None}):
            with self.subTest(change=change),self.assertRaises(ValueError):validate_chronology({**self.evidence(),**change},'2026-10-24 12:00:00')
