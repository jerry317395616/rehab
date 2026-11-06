import copy
import json
import unittest

from rehab.document_v10_document_rules import document_category,document_type_matches,staff_display_rows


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


if __name__=='__main__':unittest.main()
