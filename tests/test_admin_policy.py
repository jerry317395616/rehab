import json
import unittest
from pathlib import Path
from rehab.admin_policy import validate_payload, transition, import_preview, simulate_rule, safe_payload, digest

class AdminPolicyTests(unittest.TestCase):
    def test_secrets_never_enter_forms_or_audit(self):
        for value in ({'password':'x'},{'nested':{'api_secret':'x'}},{'rows':[{'private_key':'x'}]}):
            with self.assertRaises(ValueError):safe_payload(value)

    def test_unknown_receipt_is_not_a_failed_business_action(self):
        for action in ['retry','deploy','sign','charge','restore']:
            with self.assertRaises(ValueError):transition('Approved',action)

    def test_independent_workflow_statuses(self):
        self.assertEqual(transition('Draft','submit'),'Pending Review')
        self.assertEqual(transition('Pending Review','approve'),'Approved')
        self.assertEqual(transition('In Progress','feedback'),'Pending Verification')
        self.assertEqual(transition('Pending Verification','verify'),'Completed')
        with self.assertRaises(ValueError):transition('Draft','activate')
        with self.assertRaises(ValueError):transition('Approved','verify')

    def test_import_keeps_conflicts_and_missing_rows(self):
        rows=import_preview([{'code':'PT001','label':'项目一'},{'code':'PT001','label':'重复'},{'label':'缺编码'}])
        self.assertEqual([r['valid'] for r in rows],[True,False,False])
        self.assertEqual(len(rows),3)

    def test_import_sources_are_separate(self):
        rows=import_preview([{'system':'A','code':'1','label':'a'},{'system':'B','code':'1','label':'b'}])
        self.assertTrue(all(r['valid'] for r in rows))

    def test_hard_gate_cannot_be_simulated_as_success(self):
        rows=simulate_rule({'domain':'排程','configuration':{}},[{'input':{'signature_valid':False},'expected':'Allow'}])
        self.assertFalse(rows[0]['passed']);self.assertEqual(rows[0]['actual'],'Block')

    def test_missing_risk_is_manual_review(self):
        self.assertEqual(simulate_rule({'domain':'筛查','configuration':{}},[{'input':{},'expected':'Review'}])[0]['actual'],'Review')

    def test_duplicate_notification_detects_failed_case(self):
        c=[{'input':{'same_business_key':True},'expected':'Block'}]
        self.assertFalse(simulate_rule({'domain':'消息','configuration':{}},c)[0]['passed'])
        self.assertTrue(simulate_rule({'domain':'消息','configuration':{'deduplicate':True}},c)[0]['passed'])

    def test_qualification_dates_and_evidence_required(self):
        with self.assertRaises(ValueError):validate_payload('qualification',{'title':'续期','staff':'EMP1'})
        with self.assertRaises(ValueError):validate_payload('qualification',{'title':'续期','staff':'EMP1','therapy_type':'PT','valid_from':'2026-11-10','valid_to':'2026-11-01','evidence_reference':'DOC1','reviewer':'doctor'})

    def test_source_crosswalk_complete(self):
        catalog=json.loads((Path(__file__).resolve().parents[1]/'rehab/admin_catalog.json').read_text(encoding='utf-8'))
        states=[s for m in catalog for s in m['states']]
        self.assertEqual(len(catalog),7);self.assertEqual(len(states),72);self.assertEqual(len({s['id'] for s in states}),72)
        self.assertEqual(sum(len(s['views']) for s in states),114)

    def test_digest_ignores_property_order(self):
        self.assertEqual(digest({'x':1,'y':2}),digest({'y':2,'x':1}))

    def test_role_matrix_cannot_hide_true_permissions_in_strings_or_duplicates(self):
        base={'title':'岗位','role_name':'岗位','role_code':'QA_ROLE','scope':'本机构'}
        with self.assertRaises(ValueError):validate_payload('role_profile',{**base,'matrix':[{'doctype':'Rehab Order','read':'false'}]})
        with self.assertRaises(ValueError):validate_payload('role_profile',{**base,'matrix':[{'doctype':'Rehab Order','read':True},{'doctype':'Rehab Order','read':False}]})
        validate_payload('role_profile',{**base,'matrix':[{'doctype':'Rehab Order','read':True},{'doctype':'Rehab Order','write':True,'if_owner':True}]})

    def test_association_identifiers_cannot_be_database_filter_objects(self):
        with self.assertRaisesRegex(ValueError,'staff'):
            validate_payload('qualification',{'title':'资质','staff':{'email':['like','%']}})

if __name__=='__main__':unittest.main()
