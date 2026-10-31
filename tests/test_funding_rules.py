import unittest
from rehab.funding_rules import normalize,kind,compatible,order_snapshot,in_period,selected,family

def control():return dict(schema='rehab-funding-control-v1',company='A',title='Actual control',mode='Required',valid_from='2026-10-26',valid_to='2026-12-31',review_due_on='2026-12-31',reference='Independent actual institution attestation')
def binding():return dict(schema='rehab-funding-binding-v1',company='A',patient='P',rehab_order='O',insurance_case='C',valid_from='2026-10-26',valid_to='2026-10-27',reference='Actual episode, never inferred from patient alone')
def row(n,status='Verified',start='2026-10-01',end='2026-12-31'):return dict(name=str(n),version=n,status=status,valid_from=start,valid_to=end,reviewed_at='2026-10-01',review_due_on='2026-12-31')

class FundingRules(unittest.TestCase):
    def test_control_requires_explicit_real_period_and_mode(self):self.assertEqual(normalize('control',control())['mode'],'Required')
    def test_unknown_control_flag_cannot_disable_gates(self):
        c=control();c['ignore_insurance']=True;self.assertRaises(ValueError,normalize,'control',c)
    def test_invalid_kind_and_untyped_target_are_rejected(self):
        for k in (None,[],{},'Company','__import__'):self.assertRaises(ValueError,kind,k)
    def test_binding_cannot_claim_its_own_self_pay_mode(self):
        b=binding();b['mode']='Self Pay';self.assertRaises(ValueError,normalize,'binding',b)
    def test_control_suspension_requires_the_same_explicit_schema(self):
        c=control();c['mode']='Suspended';self.assertEqual(normalize('control',c)['mode'],'Suspended')
    def test_family_does_not_change_with_a_case_replacement(self):
        a=binding();b={**a,'insurance_case':'C2'};self.assertEqual(family('binding',a),family('binding',b))
    def test_different_orders_do_not_share_a_family(self):
        a=binding();self.assertNotEqual(family('binding',a),family('binding',{**a,'rehab_order':'O2'}))
    def test_outpatient_cannot_use_inpatient_funding(self):
        self.assertRaises(ValueError,compatible,dict(company='A',patient='P',care_setting='Outpatient',inpatient_record=None),dict(company='A',patient='P',episode_type='Inpatient Record',episode='IP'))
    def test_bedside_requires_the_same_actual_inpatient_record(self):
        o=dict(company='A',patient='P',care_setting='Bedside',inpatient_record='IP');compatible(o,dict(company='A',patient='P',episode_type='Inpatient Record',episode='IP'));self.assertRaises(ValueError,compatible,o,dict(company='A',patient='P',episode_type='Inpatient Record',episode='IP2'))
    def test_same_patient_does_not_override_company(self):
        self.assertRaises(ValueError,compatible,dict(company='A',patient='P',care_setting='Outpatient'),dict(company='B',patient='P',episode_type='Patient Encounter',episode='V'))
    def test_empty_link_representations_have_the_same_financial_identity(self):self.assertEqual(order_snapshot({'inpatient_record':None}),order_snapshot({'inpatient_record':''}))

    def test_explicit_outpatient_link_must_match_insurance_encounter(self):
        order=dict(company='A',patient='P',care_setting='Outpatient',inpatient_record=None,patient_encounter='visit-a')
        compatible(order,dict(company='A',patient='P',episode_type='Patient Encounter',episode='visit-a'))
        with self.assertRaises(ValueError):compatible(order,dict(company='A',patient='P',episode_type='Patient Encounter',episode='visit-b'))
        self.assertEqual(order_snapshot(order)['patient_encounter'],'visit-a')
        self.assertNotIn('patient_encounter',order_snapshot({**order,'patient_encounter':None}))
    def test_actual_service_must_be_inside_the_attested_period(self):
        in_period(binding(),'2026-10-27 12:00:00');self.assertRaises(ValueError,in_period,binding(),'2026-10-28')
    def test_future_activation_does_not_block_earlier_operating_date(self):self.assertIsNone(selected([row(1,start='2026-10-27')],'2026-10-26','2026-10-26',True,True))
    def test_reviewed_withdrawal_does_not_restore_an_older_control(self):self.assertRaises(ValueError,selected,[row(1),row(2,'Withdrawn')],'2026-10-26','2026-10-26',True,True)
    def test_expired_control_is_not_an_optional_missing_control(self):self.assertRaises(ValueError,selected,[row(1,end='2026-10-25')],'2026-10-26','2026-10-26',True,True)
    def test_unreviewed_draft_cannot_override_approved_binding(self):self.assertEqual(selected([row(1),{**row(2,'Withdrawn'),'reviewed_at':None}],'2026-10-26','2026-10-26')['name'],'1')
    def test_post_service_allocation_must_name_the_actual_single_service_date(self):
        a=dict(schema='rehab-funding-allocation-v1',company='A',patient='P',treatment_task='T',coverage_link='L',valid_from='2026-10-26',valid_to='2026-10-27',reference='Already performed source');self.assertRaises(ValueError,normalize,'allocation',a)

if __name__=='__main__':unittest.main()
