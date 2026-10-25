import copy,unittest
from rehab.insurance_case_rules import normalize_scope,normalize_case,select_version,episode_key

def scope():return dict(schema='rehab-insurance-scope-v1',company='TEST_COMPANY',title='TEST explicit scope',source_reference='TEST actual synthetic configuration evidence',valid_from='2026-01-01',valid_to='2026-12-31',review_due_on='2026-12-31',bindings=[dict(payor='TEST_PAYOR',jurisdiction='TEST_JURISDICTION',policy_anchor='TEST_POLICY')])
def case():return dict(schema='rehab-insurance-case-v1',company='TEST_COMPANY',patient='TEST_PATIENT',episode_type='Inpatient Record',episode='TEST_EPISODE',mode='Insured',jurisdiction='TEST_JURISDICTION',scope='TEST_SCOPE',insurance_policy='TEST_NATIVE_POLICY',contract='TEST_NATIVE_CONTRACT',valid_from='2026-01-01',valid_to='2026-12-31',reference='TEST manually checked actual funding classification')
def v(number=1,**kw):return dict(name='TEST_V'+str(number),version=number,status='Published',reviewed_at='2026-01-01 00:00:00',valid_from='2026-01-01',valid_to='2026-12-31',review_due_on='2026-12-31',**kw)

class InsuranceApplicabilityContracts(unittest.TestCase):
    def test_no_default_region_policy_or_funding_mode(self):
        for source,fn,changes in [(scope(),normalize_scope,{'source_reference':''}),(scope(),normalize_scope,{'bindings':None}),(case(),normalize_case,{'reference':''}),(case(),normalize_case,{'mode':''}),(case(),normalize_case,{'jurisdiction':''}),(case(),normalize_case,{'contract':''})]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):fn({**source,**changes})
    def test_independent_fresh_normalized_values(self):
        s=scope();n=normalize_scope(s);n['bindings'][0]['jurisdiction']='OTHER';self.assertNotEqual(s,n);self.assertEqual(normalize_case(case()),case())
    def test_scope_mapping_cannot_be_ambiguous(self):
        s=scope();s['bindings'].append({**s['bindings'][0],'policy_anchor':'OTHER'});self.assertRaises(ValueError,normalize_scope,s)
    def test_self_pay_requires_blank_insurance_links(self):
        c=case();c['mode']='Self Pay';self.assertRaises(ValueError,normalize_case,c)
        c.update(jurisdiction='',insurance_policy='',contract='');self.assertEqual(normalize_case(c)['mode'],'Self Pay')
    def test_self_pay_only_scope_does_not_require_invented_payer_mapping(self):
        s=scope();s['bindings']=[];self.assertEqual(normalize_scope(s)['bindings'],[])
    def test_case_series_cannot_change_patient_or_episode(self):
        c=case();key=episode_key(c)
        for k in ('company','patient','episode_type','episode'):self.assertNotEqual(key,episode_key({**c,k:'OTHER'}))
        self.assertEqual(key,episode_key({**c,'mode':'Self Pay','valid_from':'2026-02-01'}))
    def test_episode_types_and_unknown_fields_are_rejected(self):
        for changes in ({'episode_type':'Patient'},{'episode':''},{'verified':True},{'clinical_checks_active':True},{'valid_to':'2025-01-01'}):self.assertRaises(ValueError,normalize_case,{**case(),**changes})
    def test_future_version_does_not_prematurely_disable_current(self):
        rows=[v(),{**v(2),'valid_from':'2026-11-01'}];self.assertEqual(select_version(rows,'2026-10-25','2026-10-25')['version'],1)
    def test_future_withdrawal_does_not_disable_earlier_service(self):
        rows=[v(),{**v(2),'valid_from':'2026-11-01','status':'Withdrawn'}];self.assertEqual(select_version(rows,'2026-10-25','2026-10-25')['version'],1)
    def test_withdrawn_latest_never_falls_back(self):
        rows=[v(),{**v(2),'valid_from':'2026-10-01','status':'Withdrawn'}];self.assertRaises(ValueError,select_version,rows,'2026-10-25','2026-10-25')
    def test_expired_latest_never_falls_back(self):
        rows=[v(),{**v(2),'valid_from':'2026-09-01','valid_to':'2026-09-30'}];self.assertRaises(ValueError,select_version,rows,'2026-10-25','2026-10-25')
    def test_drafts_and_rejections_are_not_active_versions(self):
        self.assertRaises(ValueError,select_version,[{**v(),'status':'Draft'}],'2026-10-25','2026-10-25')
        self.assertEqual(select_version([v(),{**v(2),'status':'Rejected'}],'2026-10-25','2026-10-25')['version'],1)
    def test_review_deadline_is_checked_for_historical_and_future_services(self):
        old={**v(),'review_due_on':'2026-10-01'}
        self.assertRaises(ValueError,select_version,[old],'2026-09-01','2026-10-25',require_review=True)
        self.assertRaises(ValueError,select_version,[old],'2026-10-02','2026-09-01',require_review=True)
    def test_duplicate_approved_version_is_not_arbitrarily_selected(self):
        self.assertRaises(ValueError,select_version,[v(),v()],'2026-10-25','2026-10-25')
    def test_withdrawal_of_unapproved_pending_version_does_not_revoke_approved_one(self):
        rows=[v(),{**v(2),'status':'Withdrawn','reviewed_at':None}]
        self.assertEqual(select_version(rows,'2026-10-25','2026-10-25')['version'],1)
    def test_missing_approved_review_evidence_is_not_accepted(self):
        self.assertRaises(ValueError,select_version,[{**v(),'reviewed_at':None}],'2026-10-25','2026-10-25')

if __name__=='__main__':unittest.main()
