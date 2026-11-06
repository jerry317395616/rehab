import unittest
from datetime import datetime

from rehab.treatment_v9_nursing_rules import observation, handover_step, unique_workload


class NursingFacts(unittest.TestCase):
    clock = datetime(2026, 11, 6, 12)

    def test_empty_draft_is_not_a_completed_observation(self):
        self.assertEqual(observation({}, self.clock)['facts'], '')
        with self.assertRaises(ValueError):
            observation({}, self.clock, True)

    def test_unmeasured_values_stay_absent_not_zero(self):
        result = observation({'observed_at':'2026-11-06 11:59:00','phase':'Before','facts':'患者已在现场',
                              'vitals':{'temperature':None,'pulse':0,'spo2':''}}, self.clock, True)
        self.assertEqual(result['vitals'], {'pulse':0.0})
        self.assertIn('不自动生成临床判断', result['threshold_policy'])

    def test_retroactive_entry_requires_explanation_and_original_source(self):
        value = dict(observed_at='2026-11-05 10:00:00',phase='After',facts='实测记录')
        with self.assertRaises(ValueError):
            observation(value,self.clock,True)
        value['late_reason'] = '网络中断，按本人原纸质记录核对补录'
        self.assertEqual(observation(value,self.clock,True)['observed_at'],value['observed_at'])

    def test_invalid_or_future_measurements_are_not_accepted(self):
        for value in ('NaN','Infinity',True,-1,{'bad':1}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                observation({'vitals':{'pulse':value}},self.clock)
        with self.assertRaises(ValueError):
            observation({'observed_at':'2026-11-06 12:01:00'},self.clock)

    def test_risk_handover_requires_actual_responsible_actor_and_sequence(self):
        self.assertEqual(handover_step('Pending','accept','nurse','doctor','doctor',True,False),'Accepted')
        self.assertEqual(handover_step('Accepted','review','nurse','doctor','doctor',True,False),'Reviewed')
        self.assertEqual(handover_step('Reviewed','recheck','nurse','doctor','nurse',False,True),'Rechecked')
        for args in [('Pending','review','nurse','doctor','doctor',True,False),
                     ('Pending','accept','nurse','doctor','other',True,False),
                     ('Accepted','review','nurse','doctor','doctor',False,True),
                     ('Reviewed','recheck','nurse','doctor','doctor',True,False)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                handover_step(*args)

    def test_unique_sources_remain_separate_business_counts(self):
        rows = [{'kind':'Check','name':'same'}, {'kind':'Check','name':'same'},
                {'kind':'Observation','name':'same'}, {'kind':'TreatmentExecution','name':'run'}]
        result = unique_workload(rows)
        self.assertEqual(len(result),3)
        self.assertEqual(sum(r['kind']=='TreatmentExecution' for r in result),1)


if __name__ == '__main__':
    unittest.main()
