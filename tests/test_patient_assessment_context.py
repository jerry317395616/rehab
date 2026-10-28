import unittest
from rehab.patient_portal_rules import assessment_episode,assessment_comparison_scope,assessment_comparison_filters

class PatientAssessmentContext(unittest.TestCase):
    def test_same_admission_allows_bedside_and_ward_but_keeps_visit_identity(self):
        values=[assessment_episode(dict(care_setting=s,inpatient_record='ip',patient_encounter='')) for s in ('Inpatient','Bedside')]
        self.assertEqual(values[0],values[1]);self.assertEqual(assessment_comparison_filters(values[0],'anchor','Encounter'),{'inpatient_record':'ip','patient_encounter':['is','not set']})
    def test_outpatient_does_not_include_other_encounters(self):
        c=assessment_episode(dict(care_setting='Outpatient',patient_encounter='pe'))
        self.assertEqual(assessment_comparison_filters(c,'anchor','Encounter'),{'inpatient_record':['is','not set'],'patient_encounter':'pe'})
    def test_unlinked_history_does_not_become_an_invented_episode(self):
        c=assessment_episode(dict(care_setting='Outpatient'))
        self.assertEqual(c['kind'],'Unlinked');self.assertEqual(assessment_comparison_filters(c,'anchor','Encounter'),{'name':'anchor'})
    def test_all_visits_requires_explicit_scope(self):
        c=assessment_episode(dict(care_setting='Inpatient',inpatient_record='ip'))
        self.assertEqual(assessment_comparison_filters(c,'anchor','All'),{})
        self.assertNotEqual(assessment_comparison_filters(c,'anchor','Encounter'),{})
    def test_invalid_scope_rejected(self):
        for value in (None,'all','',True,{},[]):
            with self.subTest(value=value),self.assertRaises(ValueError):assessment_comparison_scope(value)
    def test_cross_setting_and_ambiguous_context_rejected(self):
        for d in (dict(care_setting='Outpatient',inpatient_record='ip'),dict(care_setting='Bedside',patient_encounter='pe'),dict(care_setting='Inpatient',inpatient_record='ip',patient_encounter='pe')):
            with self.subTest(d=d),self.assertRaises(ValueError):assessment_episode(d)

if __name__=='__main__':unittest.main()
