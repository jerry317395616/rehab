"""V11 authoring must preserve source scope and cannot bypass missing facts."""
import copy
import unittest
from rehab.billing_v11_insurance_rules import code, policy, comparison, trial_ready
from tests.test_insurance_v2_rules import policy as native_policy, facts, service


class InsuranceWorkspaceRules(unittest.TestCase):
    def mapping(self):
        p=native_policy()
        return dict(title='TEST coding',company=p['company'],payor=p['payor'],jurisdiction=p['jurisdiction'],
            source_reference='Synthetic evidence only',source_version='TEST-V1',valid_from=p['valid_from'],valid_to=p['valid_to'],catalog=p['catalog'])

    def definition(self):
        p=native_policy()
        return {k:v for k,v in p.items() if k not in ('catalog','schema')}

    def test_coding_is_independent_of_rule_conditions(self):
        c=code(self.mapping());self.assertNotIn('rules',c)
        self.assertEqual(policy(self.definition(),[c]),native_policy())

    def test_cross_company_payor_or_region_mapping_is_rejected(self):
        for key in ('company','payor','jurisdiction'):
            c=self.mapping();c[key]='OTHER'
            with self.subTest(key=key),self.assertRaises(ValueError):policy(self.definition(),[c])

    def test_code_validity_bounds_rule_applicability(self):
        c=self.mapping();c['valid_from']='2026-02-01'
        with self.assertRaises(ValueError):policy(self.definition(),[c])

    def test_standard_code_and_source_version_are_mandatory(self):
        c=self.mapping();c['source_version']=''
        with self.assertRaises(ValueError):code(c)
        c=self.mapping();c['catalog'][0]['code_value']=''
        with self.assertRaises(ValueError):code(c)

    def test_comparison_seals_difference_without_mutating_facts(self):
        original=native_policy();candidate=copy.deepcopy(original);candidate['rules'][0]['params']['maximum']='1'
        f=facts(history=[service('prior',start='2026-10-25 08:00:00')]);before=copy.deepcopy(f)
        result=comparison(candidate,original,f)
        self.assertTrue(result['changed']);self.assertEqual(result['before']['status'],'Pass');self.assertEqual(result['after']['status'],'Blocked')
        self.assertEqual(f,before);self.assertFalse(result['billing_authorized'])

    def test_missing_history_cannot_become_pass(self):
        result=comparison(native_policy(),native_policy(),facts(history_complete=False))
        self.assertTrue(result['missing']);self.assertNotEqual(result['after']['status'],'Pass')

    def test_version_metadata_alone_is_not_a_changed_outcome(self):
        original=native_policy();candidate=copy.deepcopy(original);candidate['title']='New version title'
        result=comparison(candidate,original,facts())
        self.assertFalse(result['changed'])
        self.assertNotEqual(result['before']['policy_digest'],result['after']['policy_digest'])

    def test_trial_cannot_follow_edited_rule_or_unreviewed_difference(self):
        trial=dict(rule_digest='v1',rows=[dict(check='C1',changed=True)])
        self.assertRaises(ValueError,trial_ready,trial,'v2',['C1'])
        self.assertRaises(ValueError,trial_ready,trial,'v1',[])
        self.assertTrue(trial_ready(trial,'v1',['C1']))

    def test_no_sample_does_not_count_as_upgrade_validation(self):
        self.assertRaises(ValueError,trial_ready,dict(rule_digest='v1',rows=[]),'v1',[])

    def test_approved_disposition_cannot_turn_unknown_trial_into_pass(self):
        trial=dict(rule_digest='v1',rows=[dict(check='C1',changed=True,missing=True,after=dict(status='Unknown'))])
        self.assertRaises(ValueError,trial_ready,trial,'v1',['C1'])

if __name__=='__main__':unittest.main()
