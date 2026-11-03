import unittest
from rehab.census_rules import summarize

class FullHospitalCensusTests(unittest.TestCase):
    def test_patient_with_multiple_visits_is_counted_once_per_dimension(self):
        match=lambda risk,region,group:dict(state='Matched',risk=risk,region=region,disease_group=group)
        rows=[dict(patient='P1',department='内科',state='Matched',matches=[match('High','Trunk','A')]),
              dict(patient='P1',department='外科',state='Matched',matches=[match('High','Trunk','A'),match('Review','UpperLimb','B')]),
              dict(patient='P2',department='内科',state='Unknown',matches=[])]
        s=summarize(rows)
        self.assertEqual((s['patients'],s['visits']),(2,3))
        self.assertEqual(s['risk'],{'High':1,'Review':1})
        self.assertEqual(s['regions'],{'Trunk':1,'UpperLimb':1})
        self.assertEqual(s['departments'],{'内科':2,'外科':1})
        self.assertEqual(s['states'],{'Matched':1,'Unknown':1})

if __name__=='__main__':unittest.main()
