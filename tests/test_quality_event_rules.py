import unittest
from datetime import date,datetime,time,timedelta,timezone
from rehab.quality_event_rules import session_time,assessment_time,classify,order_matches,assessment_matches,treatment_snapshot,assessment_snapshot
from rehab.assessment_rules import snapshot_from_task,digest


class QualityClinicalEventTests(unittest.TestCase):
    def test_recorded_times_are_not_inferred_from_dates(self):
        self.assertIsNone(session_time(date(2026,10,1),None))
        self.assertIsNone(session_time(None,time(10)))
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

    def test_snapshot_changes_when_clinical_source_changes(self):
        session=dict(name='S',patient='P',company='C',therapy_type='T',rehab_order='O',docstatus=1,start_date='2026-10-01',start_time='10:00:00')
        order=dict(name='O',patient='P',company='C',therapy_type='T',inpatient_record='IP',care_setting='Inpatient',clinical_department='D',status='Authorized')
        value=treatment_snapshot(session,order)
        self.assertEqual(value['session']['occurred_at'],'2026-10-01 10:00:00')
        self.assertNotEqual(value,treatment_snapshot({**session,'docstatus':2},order))
        self.assertNotEqual(value,treatment_snapshot({**session,'start_time':'10:01:00'},order))
        self.assertNotEqual(value,treatment_snapshot(session,{**order,'inpatient_record':'OTHER'}))
        with self.assertRaises(ValueError):treatment_snapshot({**session,'start_time':None},order)

    def test_assessment_snapshot_requires_valid_archive_and_detects_changes(self):
        row=dict(name='A',patient='P',company='C',department='D',inpatient_record='IP',patient_encounter=None,care_setting='Inpatient',status='Completed',docstatus=1,
                 assessed_at='2026-10-01 10:00:00',submitted_at='2026-10-01 11:00:00',assessment_template='T',template_name_snapshot='TEST',template_description='',
                 score_algorithm='sum-integer-v1',scale_min=0,scale_max=4,total_score=2,responses=[dict(idx=1,parameter='TEST',description='TEST',minimum_score=0,maximum_score=4,answered=1,score=2)])
        row['template_digest']=digest(snapshot_from_task(row));value=assessment_snapshot(row)
        self.assertEqual(value['assessed_at'],'2026-10-01 10:00:00')
        self.assertNotEqual(value,assessment_snapshot({**row,'assessed_at':'2026-10-01 10:01:00'}))
        with self.assertRaises(ValueError):assessment_snapshot({**row,'total_score':3})
        with self.assertRaises(ValueError):assessment_snapshot({**row,'assessed_at':'2026-10-01 12:00:00'})


if __name__=='__main__':unittest.main()
