import unittest
from rehab.outpatient_day_rules import care_setting,scheduled_patients,distinct_patient_count,status_counts


class OutpatientDayRulesTests(unittest.TestCase):
    def test_unknown_does_not_become_outpatient(self):
        self.assertEqual(care_setting(None),'Unknown')
        self.assertEqual(care_setting('Emergency'),'Unknown')
        self.assertEqual(care_setting('Outpatient'),'Outpatient')

    def test_patients_are_distinct_and_overlap_does_not_inflate_total(self):
        rows=[dict(patient='A',care_setting='Outpatient',status='Scheduled'),
              dict(patient='A',care_setting='Outpatient',status='Accepted'),
              dict(patient='A',care_setting='Inpatient',status='Completed'),
              dict(patient='B',care_setting='Bedside',status='Scheduled'),
              dict(patient='C',care_setting='Outpatient',status='Cancelled'),
              dict(patient='D',care_setting=None,status='Scheduled')]
        result=scheduled_patients(rows)
        self.assertEqual(result['total'],3)
        self.assertEqual(result['task_count'],5)
        self.assertEqual(result['by_care'],dict(Outpatient=1,Inpatient=1,Bedside=1,Unknown=1))

    def test_patient_counts_and_record_counts_are_different(self):
        rows=[dict(patient='A',status='Completed'),dict(patient='A',status='Completed'),dict(patient='B',status='Open')]
        self.assertEqual(distinct_patient_count(rows),2)
        self.assertEqual(status_counts(rows),{'Completed':2,'Open':1})

    def test_empty_and_missing_patient_cannot_create_patient_count(self):
        self.assertEqual(scheduled_patients([dict(patient=None,status='Scheduled')])['total'],0)
        self.assertEqual(distinct_patient_count([]),0)

if __name__=='__main__':unittest.main()
