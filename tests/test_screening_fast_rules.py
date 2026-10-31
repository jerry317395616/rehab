import unittest
from datetime import date, timedelta

from rehab.screening_fast_rules import admissions, fingerprint


class FastScreeningRulesTests(unittest.TestCase):
    def test_inpatient_diagnosis_changes_but_order_does_not(self):
        record=dict(name='IP',patient='P',company='C',status='Admitted',docstatus=0,
                    admitted_datetime='2026-10-31 10:00:00',diagnosis=[dict(diagnosis='A'),dict(diagnosis='B')])
        before=fingerprint('Inpatient Record',record)
        self.assertEqual(before,fingerprint('Inpatient Record',{**record,'diagnosis':list(reversed(record['diagnosis']))}))
        changed=fingerprint('Inpatient Record',{**record,'diagnosis':[dict(diagnosis='C')]})
        self.assertEqual(admissions('Inpatient Record',before,changed),('IP',))

    def test_patient_episode_moves_invalidate_both_without_unrelated_changes(self):
        record=dict(inpatient_record='IP-A',patient_name='TEST',dob=date(2000,1,1),private='old')
        before=fingerprint('Patient',record)
        self.assertEqual(before,fingerprint('Patient',{**record,'private':'new'}))
        after=fingerprint('Patient',{**record,'inpatient_record':'IP-B'})
        self.assertEqual(admissions('Patient',before,after),('IP-A','IP-B'))

    def test_submitted_vital_changes_and_cancellation_trigger(self):
        record=dict(inpatient_record='IP',patient='P',company='C',docstatus=1,signs_date=date(2026,10,31),signs_time=timedelta(0),pulse='80')
        current=fingerprint('Vital Signs',record)
        self.assertEqual(admissions('Vital Signs',None,current),('IP',))
        self.assertEqual(admissions('Vital Signs',current,fingerprint('Vital Signs',{**record,'pulse':'81'})),('IP',))
        self.assertEqual(admissions('Vital Signs',current,fingerprint('Vital Signs',{**record,'docstatus':2})),('IP',))
        self.assertEqual(admissions('Vital Signs',None,fingerprint('Vital Signs',{**record,'docstatus':0})),())

    def test_reverted_source_does_not_trigger(self):
        value=fingerprint('Patient',dict(inpatient_record='IP',patient_name='P',dob='2000-01-01'))
        self.assertEqual(admissions('Patient',value,value),())
        with self.assertRaises(ValueError):fingerprint('Unknown',{})
