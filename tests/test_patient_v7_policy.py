import unittest
from datetime import datetime
from rehab.patient_v7_policy import period,request_id,mapping,identifier,independent_states,pause_scope
from rehab.treatment_hold_rules import applies,covers_time,overlaps_hold,requires_replan


class ScopedClinicalPauseTest(unittest.TestCase):
    def setUp(self):
        self.order=dict(name='O',patient='P',company='C',care_setting='Inpatient',inpatient_record='V',therapy_type='PT')
        self.hold=dict(status='Active',patient='P',company='C',encounter_key='ip:V',therapy_type='PT',therapist='T1',
            paused_at='2026-11-05 08:30:00',scope_starts_at='2026-11-05 09:00:00',scope_ends_at='2026-11-05 11:00:00')

    def test_other_project_therapist_or_visit_continues(self):
        for order,user in [({**self.order,'therapy_type':'OT'},'T1'),(self.order,'T2'),({**self.order,'inpatient_record':'V2'},'T1')]:
            self.assertFalse(applies(self.hold,order,user,'task'))

    def test_unknown_project_does_not_bypass_guard(self):
        self.assertTrue(applies(self.hold,{**self.order,'therapy_type':None},None,None))

    def test_half_open_schedule_and_execution_boundaries(self):
        self.assertFalse(covers_time(self.hold,'2026-11-05 08:00:00','2026-11-05 09:00:00'))
        self.assertTrue(covers_time(self.hold,'2026-11-05 08:59:00','2026-11-05 09:01:00'))
        self.assertTrue(covers_time(self.hold,'2026-11-05 10:59:00','2026-11-05 11:01:00'))
        self.assertFalse(covers_time(self.hold,'2026-11-05 11:00:00','2026-11-05 12:00:00'))
        self.assertTrue(covers_time(self.hold,'2026-11-05 09:00:00'))
        self.assertFalse(covers_time(self.hold,'2026-11-05 11:00:00'))

    def test_charge_uses_actual_interval_not_registration_time(self):
        self.assertFalse(overlaps_hold(self.hold,self.order,'T1','task',datetime(2026,11,5,8,30),datetime(2026,11,5,9)))
        self.assertTrue(overlaps_hold(self.hold,self.order,'T1','task',datetime(2026,11,5,9),datetime(2026,11,5,9,30)))
        self.assertFalse(overlaps_hold(self.hold,self.order,'T2','task',datetime(2026,11,5,9),datetime(2026,11,5,9,30)))

    def test_early_resume_only_shortens_original_pause(self):
        hold={**self.hold,'status':'Resumed','resumed_at':'2026-11-05 10:00:00'}
        self.assertTrue(covers_time(hold,'2026-11-05 09:30:00'))
        self.assertFalse(covers_time(hold,'2026-11-05 10:00:00'))
        self.assertTrue(requires_replan(hold,self.order,'T1','task',datetime(2026,11,5,9,30)))

    def test_late_resume_never_extends_original_bounded_pause(self):
        hold={**self.hold,'status':'Resumed','resumed_at':'2026-11-05 14:00:00'}
        self.assertFalse(covers_time(hold,'2026-11-05 12:00:00'))
        self.assertFalse(requires_replan(hold,self.order,'T1','task',datetime(2026,11,5,12)))

    def test_legacy_pause_keeps_existing_open_ended_semantics(self):
        hold={k:v for k,v in self.hold.items() if not k.startswith('scope_')}
        self.assertTrue(covers_time(hold,'2026-11-06 12:00:00'))


class ClinicalWorkspaceInputTest(unittest.TestCase):
    def test_patient_wide_pause_requires_explicit_choice(self):
        base=dict(scope_starts_at='2026-11-05 09:00',scope_ends_at='2026-11-05 10:00',reason_category='临床观察')
        with self.assertRaises(ValueError):pause_scope(base)
        self.assertEqual(pause_scope({**base,'scope_dimension':'patient'})['scope_dimension'],'patient')
        with self.assertRaises(ValueError):pause_scope({**base,'scope_dimension':'project'})
        with self.assertRaises(ValueError):pause_scope({**base,'scope_dimension':'patient','therapist':'someone'})
        self.assertEqual(pause_scope({**base,'scope_dimension':'project','therapy_type':'PT'})['therapy_type'],'PT')

    def test_hospital_time_must_be_complete_naive_and_forward(self):
        for start,end in [('2026-11-05T10:00:00Z','2026-11-05T11:00:00Z'),('2026-11-05 11:00','2026-11-05 11:00'),('invalid',''),(None,None)]:
            with self.assertRaises(ValueError):period(start,end)
        self.assertEqual(period('2026-11-05 10:00','2026-11-05 11:00')[0],datetime(2026,11,5,10))

    def test_request_id_cannot_be_renamed_or_injected(self):
        for value in ['one',{},'1'*36,'../../patient','00000000-0000-0000-0000-00000000000z']:
            with self.assertRaises((ValueError,TypeError)):request_id(value)
        self.assertEqual(request_id('36A3D6D8-8240-40E0-8AAF-60C6FD058104'),'36a3d6d8-8240-40e0-8aaf-60c6fd058104')

    def test_structural_limits_and_empty_identity(self):
        for value in [[],None,{str(i):1 for i in range(41)}]:
            with self.assertRaises(ValueError):mapping(value)
        for value in ['',None,{},'a'*161]:
            with self.assertRaises(ValueError):identifier(value)

    def test_execution_signature_and_his_receipt_remain_independent(self):
        value=independent_states({'status':'Authorized','signature_verified':False},[{'status':'Completed'}],fees={'status':'Submitted'})
        self.assertEqual(value['executions'],['Completed'])
        self.assertFalse(value['ca_verified']);self.assertFalse(value['billing_confirmed'])
