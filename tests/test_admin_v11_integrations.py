"""Adversarial, database-independent checks for V11 integration boundaries."""
import unittest
from rehab.admin_v11_integration_rules import configuration,simulate,mapping_preview,migration_preview


class IntegrationRulesTest(unittest.TestCase):
    def test_display_window_does_not_block_treatment(self):
        rows=simulate({'domain':'排程','configuration':{'window_days':1,'page_size':20}},[
            {'input':{'days_from_today':120,'signature_valid':True,'qualification_valid':True,'capacity_available':True},'expected':'Allow'}])
        self.assertTrue(rows[0]['passed'])

    def test_clinical_review_is_required_without_external_signature(self):
        value = {'domain': '医嘱', 'configuration': {'approval_mode': 'ClinicalConfirmation'}}
        cases = [
            {'input': {'clinical_reviewed': True, 'signature_valid': False}, 'expected': 'Allow'},
            {'input': {'clinical_reviewed': False, 'override': True}, 'expected': 'Block'},
        ]
        self.assertTrue(all(row['passed'] for row in simulate(value, cases)))
        with self.assertRaises(ValueError):
            configuration({'domain': '医嘱', 'configuration': {'require_clinical_review': False}})

    def test_soft_conflict_requires_authorization_and_reason(self):
        rows=simulate({'domain':'排程','configuration':{}},[
            {'input':{'soft_conflict':True,'exception_authorized':True},'expected':'Block'},
            {'input':{'soft_conflict':True,'exception_authorized':True,'reason':'错峰调整'},'expected':'Allow'}])
        self.assertTrue(all(row['passed'] for row in rows))

    def test_message_duplicate_and_unknown_never_resend(self):
        value={'domain':'消息','configuration':{'channels':['In App','WeCom'],'deduplicate':True}}
        rows=simulate(value,[{'input':{'same_business_key':True},'expected':'Block'},
                             {'input':{'channel_timeout':True},'expected':'Review'}])
        self.assertTrue(all(row['passed'] for row in rows))
        with self.assertRaises(ValueError):configuration({'domain':'消息','configuration':{'channels':['WeCom'],'deduplicate':True}})

    def test_mapping_cannot_manufacture_authorization(self):
        for target in ('status','docstatus','signed_by','signature_verified','clinical_reviewer'):
            with self.assertRaises(ValueError):mapping_preview([{'source':'state','target':target}],[])
        rows=mapping_preview([{'source':'state','target':'source_status'}],[{'input':{'state':'done'},'expected':{'source_status':'done'}}])
        self.assertTrue(rows[0]['passed'])
        rows=mapping_preview([{'source':'identity','target':'external_id'}],[{'input':{},'expected':{'external_id':None}}])
        self.assertFalse(rows[0]['passed'])

    def test_different_encounters_never_merge_episodes(self):
        data={'isolated_target':'isolated-validation','source_rows':[
            {'kind':'patient','source_id':'P1'},
            {'kind':'encounter','source_id':'V1','patient_id':'P1'},
            {'kind':'encounter','source_id':'V2','patient_id':'P1'},
            {'kind':'episode','source_id':'E1','patient_id':'P1','encounter_id':'V1'},
            {'kind':'execution','source_id':'T1','patient_id':'P1','encounter_id':'V2','episode_id':'E1'}]}
        rows=migration_preview(data)
        self.assertFalse(rows[-1]['passed'])
        self.assertIn('疗程关系缺失或混入其他就诊',rows[-1]['errors'])

    def test_documents_require_original_attachment_and_signature(self):
        data={'isolated_target':'isolated-validation','source_rows':[
            {'kind':'patient','source_id':'P1'},
            {'kind':'encounter','source_id':'V1','patient_id':'P1'},
            {'kind':'episode','source_id':'E1','patient_id':'P1','encounter_id':'V1'},
            {'kind':'document','source_id':'D1','patient_id':'P1','encounter_id':'V1','episode_id':'E1'}]}
        rows=migration_preview(data)
        self.assertFalse(rows[-1]['passed'])
        self.assertEqual(len(rows[-1]['errors']),2)
        data['source_rows'][-1].update(attachment_reference='original.pdf',signature_reference='original-ca-evidence')
        row=migration_preview(data)[-1]
        self.assertTrue(row['passed'])
        self.assertIn('仍须原件核验',row['evidence'])


if __name__=='__main__':unittest.main()
