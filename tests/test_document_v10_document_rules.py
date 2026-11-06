import copy
import json
import unittest

from rehab.document_v10_document_rules import document_category,document_type_matches,staff_display_rows,document_current_state,document_status_matches,document_page_size


class DocumentCategories(unittest.TestCase):
    def test_only_five_document_categories(self):
        for value in ('Assessment','Execution','Consent','Communication','Summary'):
            self.assertEqual(document_category(value),value)
            self.assertTrue(document_type_matches(value))
        for value in ('Order','CareCourse','DocumentRevision','QCIssue',None):
            self.assertIsNone(document_category(value))
            self.assertFalse(document_type_matches(value))

    def test_revisions_remain_assessment_documents(self):
        self.assertEqual(document_category('AssessmentRevision'),'Assessment')
        self.assertTrue(document_type_matches('AssessmentRevision','Assessment'))
        self.assertFalse(document_type_matches('AssessmentRevision','Execution'))

    def test_combined_reference_tab_is_exact(self):
        self.assertTrue(document_type_matches('Communication','CommunicationSummary'))
        self.assertTrue(document_type_matches('Summary','CommunicationSummary'))
        for value in ('Assessment','AssessmentRevision','Execution','Consent','Order','CareCourse'):
            self.assertFalse(document_type_matches(value,'CommunicationSummary'))

    def test_display_projection_does_not_change_facts_or_digest_material(self):
        facts={'nodes':[{'node_key':'m001','assigned_to':'clinician@example.invalid','assigned_role':'Rehab Physician','session_number':1}]}
        original=copy.deepcopy(facts);serialized=json.dumps(facts,sort_keys=True)
        rows=staff_display_rows(facts['nodes'],{'clinician@example.invalid':'医师甲'})
        self.assertEqual(rows[0]['assigned_to_name'],'医师甲')
        self.assertNotIn('assigned_to',rows[0])
        self.assertEqual(facts,original)
        self.assertEqual(json.dumps(facts,sort_keys=True),serialized)

    def test_unregistered_name_never_falls_back_to_email(self):
        rows=staff_display_rows([{'assigned_to':'unknown@example.invalid'}],{})
        self.assertEqual(rows,[{'assigned_to_name':'姓名未登记'}])

    def test_pending_clinician_and_patient_states_are_distinct(self):
        row=dict(kind='Consent',status='Pending Signature',signature_status='Pending Signature',chain=[dict(role='Physician',status='Pending'),dict(role='Patient',status='Pending')])
        self.assertEqual(document_current_state(row)[0],'ClinicianPending')
        row['chain'][0]['status']='Verified'
        self.assertEqual(document_current_state(row)[0],'PatientPending')
        self.assertTrue(document_status_matches(row,'PatientPending'))
        self.assertFalse(document_status_matches(row,'ClinicianPending'))

    def test_archive_failure_is_visible_after_signature_completion(self):
        row=dict(kind='Communication',status='Signed',signature_status='Complete',archive_status='Failed')
        original=copy.deepcopy(row)
        self.assertEqual(document_current_state(row),('ArchiveFailed','归档失败'))
        self.assertTrue(document_status_matches(row,'ArchiveFailed'))
        self.assertTrue(document_status_matches(row,'Signed'))
        self.assertEqual(row,original)

    def test_native_completed_source_is_not_a_signed_document(self):
        self.assertEqual(document_current_state(dict(kind='Source',status='Completed',ready=True)),('SourcePending','待核对原始文书'))

    def test_archiving_cannot_hide_later_signature_verification_failure(self):
        for state,expected in [('Failed','SignatureFailed'),('Unknown','SignatureUnknown')]:
            row=dict(kind='Communication',status='Archived',archive_status='Archived',signature_status=state)
            self.assertEqual(document_current_state(row)[0],expected)
            self.assertFalse(document_status_matches(row,'Archived'))
            self.assertEqual(row['archive_status'],'Archived')

    def test_only_supported_page_sizes(self):
        for size in (20,50,100,'20','50','100'):self.assertEqual(document_page_size(size),int(size))
        for size in (None,True,0,-1,21,1000,20.0,'20.0',' 20'):
            with self.assertRaises(ValueError):document_page_size(size)


if __name__=='__main__':unittest.main()
