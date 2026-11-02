import unittest
from datetime import datetime
from rehab.discharge_rules import admission_state, in_schedule_view


class DischargeRulesTest(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,11,2,12)
        self.order=dict(patient='P',company='C',care_setting='Inpatient',inpatient_record='IP1')
        self.record=dict(name='IP1',patient='P',company='C',status='Admitted',docstatus=0,
                         admitted_datetime='2026-10-30 09:00:00',discharge_datetime=None)
        self.patient=dict(name='P',inpatient_record='IP1')
    def state(self,order=None,record=None,patient=None):
        return admission_state(order or self.order,record or self.record,patient or self.patient,self.now)
    def test_active_and_scheduled_discharge_stay_current(self):
        self.assertEqual(self.state(),'inpatient')
        self.assertEqual(self.state(record={**self.record,'status':'Discharge Scheduled'}),'inpatient')
    def test_confirmed_old_admission_stays_discharged_after_readmission(self):
        old={**self.record,'status':'Discharged','discharge_datetime':'2026-11-01 10:00:00'}
        self.assertEqual(self.state(record=old,patient={**self.patient,'inpatient_record':'IP2'}),'discharged')
    def test_missing_inconsistent_and_untrusted_data_is_unknown(self):
        self.assertEqual(self.state(order={**self.order,'inpatient_record':None}),'unknown')
        self.assertEqual(self.state(record={**self.record,'status':'Discharged'}),'unknown')
        self.assertEqual(self.state(record={**self.record,'status':'Discharged','discharge_datetime':'2026-11-03 10:00:00'}),'unknown')
        self.assertEqual(self.state(record={**self.record,'patient':'OTHER'}),'unknown')
        self.assertEqual(self.state(patient={**self.patient,'inpatient_record':'IP2'}),'unknown')
        self.assertEqual(self.state(record={**self.record,'docstatus':2}),'unknown')
    def test_outpatient_is_independent(self):
        order={**self.order,'care_setting':'Outpatient','inpatient_record':None}
        self.assertEqual(self.state(order=order),'outpatient')
        self.assertEqual(self.state(order={**order,'inpatient_record':'IP1'}),'unknown')
    def test_default_pending_and_history_are_distinct(self):
        self.assertFalse(in_schedule_view('discharged','Scheduled','current'))
        self.assertTrue(in_schedule_view('discharged','Scheduled','discharged'))
        self.assertFalse(in_schedule_view('discharged','Completed','discharged'))
        self.assertTrue(in_schedule_view('discharged','Completed','all'))
        self.assertTrue(in_schedule_view('unknown','Scheduled','current'))
        self.assertTrue(in_schedule_view('outpatient','Scheduled','current'))


if __name__=='__main__':unittest.main()
