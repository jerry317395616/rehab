import unittest
from datetime import date,datetime,time,timedelta,timezone
from rehab.quality_event_rules import session_time,assessment_time,classify,order_matches,assessment_matches


class QualityClinicalEventTests(unittest.TestCase):
    def test_recorded_times_are_not_inferred_from_dates(self):
        self.assertIsNone(session_time(date(2026,10,1),None))
        self.assertIsNone(assessment_time(None))
        with self.assertRaises(ValueError):assessment_time('2026-10-01')
        self.assertEqual(session_time(date(2026,10,1),timedelta(hours=9,minutes=5)),datetime(2026,10,1,9,5))
        self.assertEqual(session_time('2026-10-01',time(0)),datetime(2026,10,1,0,0))
        with self.assertRaises(ValueError):session_time('2026-10-01',timedelta(days=1))
        with self.assertRaises(ValueError):assessment_time(datetime(2026,10,1,tzinfo=timezone.utc))

    def test_admission_interval_does_not_imply_first_event(self):
        start=datetime(2026,10,1,10);end=datetime(2026,10,4,12)
        self.assertEqual(classify(None,start,end),'Missing')
        self.assertEqual(classify(start,start,end),'Within')
        self.assertEqual(classify(end,start,end),'Within')
        self.assertEqual(classify(end+timedelta(seconds=1),start,end),'Outside')
        with self.assertRaises(ValueError):classify(start,end,start)

    def test_explicit_admission_and_identity_match(self):
        admission=dict(name='IP',patient='P',company='C')
        session=dict(patient='P',company='C',therapy_type='T')
        order=dict(patient='P',company='C',therapy_type='T',inpatient_record='IP',care_setting='Inpatient')
        self.assertTrue(order_matches(order,admission,session))
        for patch in ({'inpatient_record':None},{'inpatient_record':'OTHER'},{'care_setting':'Outpatient'},{'patient':'OTHER'},{'company':'OTHER'},{'therapy_type':'OTHER'}):
            self.assertFalse(order_matches({**order,**patch},admission,session))
        row=dict(patient='P',company='C',inpatient_record='IP',patient_encounter=None,care_setting='Bedside',status='Completed',docstatus=1)
        self.assertTrue(assessment_matches(row,admission))
        for patch in ({'inpatient_record':'OTHER'},{'patient_encounter':'E'},{'status':'Assigned'},{'docstatus':0},{'patient':'OTHER'}):
            self.assertFalse(assessment_matches({**row,**patch},admission))


if __name__=='__main__':unittest.main()
