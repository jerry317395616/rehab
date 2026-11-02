import unittest
from datetime import datetime

from rehab.treatment_hold_rules import applies, hold_operation, operation, order_encounter, requires_replan, overlaps_hold


class TreatmentHoldRulesTest(unittest.TestCase):
    def setUp(self):
        self.order = dict(name='ORD-1', patient='P1', company='H1', care_setting='Inpatient', inpatient_record='IP1')
        self.hold = dict(status='Active', patient='P1', company='H1', encounter_key='ip:IP1',
                         rehab_order=None, treatment_task=None, therapist=None)

    def test_visit_hold_applies_only_to_matching_known_visit(self):
        self.assertTrue(applies(self.hold, self.order, 'T1', 'TASK1'))
        self.assertFalse(applies(self.hold, {**self.order, 'inpatient_record': 'IP2'}, 'T1', 'TASK1'))
        self.assertFalse(applies(self.hold, {**self.order, 'company': 'H2'}, 'T1', 'TASK1'))
        self.assertFalse(applies({**self.hold, 'status': 'Resumed'}, self.order))
        self.assertTrue(applies({**self.hold, 'status': 'Stopped'}, self.order, 'T1', 'TASK1'))

    def test_unknown_visit_cannot_bypass_hold(self):
        self.assertTrue(applies(self.hold, {**self.order, 'inpatient_record': None}))
        self.assertIsNone(order_encounter({**self.order, 'patient_encounter': 'PE1'}))

    def test_order_therapist_and_task_narrow_the_scope(self):
        hold = {**self.hold, 'rehab_order': 'ORD-1', 'therapist': 'T1', 'treatment_task': 'TASK1'}
        self.assertTrue(applies(hold, self.order, 'T1', 'TASK1'))
        self.assertFalse(applies(hold, self.order, 'T2', 'TASK1'))
        self.assertFalse(applies(hold, self.order, 'T1', 'TASK2'))
        self.assertFalse(applies(hold, {**self.order, 'name': 'ORD-2'}, 'T1', 'TASK1'))
        self.assertTrue(applies(hold, self.order, None, None))

    def test_operation_context_always_resets(self):
        with self.assertRaises(RuntimeError):
            with hold_operation('create'):
                self.assertEqual(operation(), 'create')
                raise RuntimeError()
        self.assertIsNone(operation())

    def test_resume_after_slot_requires_replan_only_for_matching_hold(self):
        end=datetime(2026,11,2,10)
        hold={**self.hold,'status':'Resumed','paused_at':datetime(2026,11,2,9),'resumed_at':datetime(2026,11,2,11)}
        self.assertTrue(requires_replan(hold,self.order,'T1','TASK1',end))
        self.assertFalse(requires_replan({**hold,'resumed_at':datetime(2026,11,2,9,30)},self.order,'T1','TASK1',end))
        self.assertFalse(requires_replan({**hold,'therapist':'T2'},self.order,'T1','TASK1',end))

    def test_resuming_does_not_authorize_backdated_execution_during_pause(self):
        start=datetime(2026,11,2,9); end=datetime(2026,11,2,10)
        hold={**self.hold,'status':'Resumed','paused_at':datetime(2026,11,2,9,30),'resumed_at':datetime(2026,11,2,10,30)}
        self.assertTrue(overlaps_hold(hold,self.order,'T1','TASK1',start,end))
        self.assertFalse(overlaps_hold(hold,self.order,'T1','TASK1',start,hold['paused_at']))
        self.assertFalse(overlaps_hold(hold,self.order,'T1','TASK1',hold['resumed_at'],datetime(2026,11,2,11)))
        self.assertFalse(overlaps_hold({**hold,'therapist':'T2'},self.order,'T1','TASK1',start,end))


if __name__ == '__main__':
    unittest.main()
