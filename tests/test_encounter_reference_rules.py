import unittest
from rehab.encounter_reference_rules import identifier,lookup,unique,source_identity,reference_operation,operation

class EncounterReferenceRules(unittest.TestCase):
    def test_identifier_preserves_exact_hospital_value(self):
        self.assertEqual(identifier('001-Ab/9','就诊号',100),'001-Ab/9')
        self.assertNotEqual(lookup('001-Ab/9'),lookup('1-Ab/9'))
        self.assertNotEqual(lookup('001-Ab/9'),lookup('001-ab/9'))
        for invalid in ('',' 1','1 ','a\nb','\u007f','<script>','x'*101,None,1):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):identifier(invalid,'就诊号',100)
    def test_uniqueness_is_scoped_to_company_and_hospital_system(self):
        self.assertNotEqual(unique('C1','HIS','001'),unique('C2','HIS','001'))
        self.assertNotEqual(unique('C1','HIS','001'),unique('C1','other','001'))
        self.assertNotEqual(unique('C1','HIS','001'),unique('C1','HIS','1'))
    def test_source_snapshot_retains_all_identity_and_dates(self):
        raw=dict(inpatient_record='I',patient='P',company='C',department=None,admitted_at='2026-01-01 10:00:00',discharged_at='2026-01-02 10:00:00',patient_name='not frozen')
        result=source_identity(raw);self.assertNotIn('patient_name',result);self.assertEqual(result['department'],'')
        self.assertNotEqual(result,source_identity(raw|{'patient':'other'}));self.assertNotEqual(result,source_identity(raw|{'discharged_at':'2026-01-03 10:00:00'}))
        with self.assertRaises(ValueError):source_identity({'patient':'P'})
    def test_operation_context_cannot_leak_after_error(self):
        self.assertIsNone(operation())
        with self.assertRaises(RuntimeError):
            with reference_operation('verify'):
                self.assertEqual(operation(),'verify');raise RuntimeError()
        self.assertIsNone(operation())
