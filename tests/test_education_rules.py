import unittest
from rehab.education_rules import recipients,receipt_state,patient_content,note,POLICY,education_operation,operation

class EducationRulesTests(unittest.TestCase):
    def test_recipient_batch_is_bounded_unique_and_deterministic(self):
        self.assertEqual(recipients('["B","A"]'),['A','B'])
        for value in ([],['A','A'],[str(n) for n in range(21)],True,[None],[False],{'access':'A'}):
            with self.subTest(value=value),self.assertRaises((ValueError,TypeError)):recipients(value)
    def test_receipts_never_turn_drafts_into_sent_or_withdrawn_into_read(self):
        self.assertEqual(receipt_state({'status':'Draft','opened_at':'x','acknowledged_at':'x'}),'Draft')
        self.assertEqual(receipt_state({'status':'Withdrawn','opened_at':'x'}),'Withdrawn')
        self.assertEqual(receipt_state({'status':'Available'}),'Available')
        self.assertEqual(receipt_state({'status':'Available','opened_at':'x'}),'Opened')
        self.assertEqual(receipt_state({'status':'Available','opened_at':'x','acknowledged_at':'x'}),'Acknowledged')
    def test_patient_view_excludes_internal_rights_and_reviewer_fields(self):
        content=dict(title='T',category='C',impairment='',summary='S',tags=[],blocks=[],references=[],review_due_on='2030-01-01',
            rights_note='internal contract',rights_basis='Permission',reviewed_by='private-account',public_access=False)
        projected=patient_content(content)
        self.assertNotIn('rights_note',projected);self.assertNotIn('reviewed_by',projected)
        self.assertEqual(projected['title'],'T')
    def test_patient_visible_note_is_explicit_and_bounded(self):
        self.assertEqual(note(' TEST '),'TEST')
        for value in ('','x'*1001,None):
            with self.assertRaises((ValueError,TypeError)):note(value)
    def test_operation_context_cannot_survive_a_failed_write(self):
        with self.assertRaises(RuntimeError):
            with education_operation('send'):
                self.assertEqual(operation(),'send');raise RuntimeError()
        self.assertIsNone(operation())
    def test_consent_scope_names_actual_service_and_separates_treatment(self):
        self.assertIn('assigned_education',POLICY['scopes']);self.assertIn('不产生治疗执行或收费',POLICY['text'])

if __name__=='__main__':unittest.main()
