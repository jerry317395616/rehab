import unittest
from rehab.patient_mpi_rules import chain_root,review_error

class PatientMPIRulesTest(unittest.TestCase):
    def test_root_follows_each_original_identity_without_changing_it(self):
        parents={'old-a':'middle','middle':'main','main':None,'unrelated':None}
        self.assertEqual(chain_root('old-a',parents),'main')
        self.assertEqual(chain_root('unrelated',parents),'unrelated')
        self.assertEqual(parents['old-a'],'middle')
    def test_cycle_and_missing_target_fail_closed(self):
        with self.assertRaises(ValueError):chain_root('a',{'a':'b','b':'a'})
        with self.assertRaises(ValueError):chain_root('a',{'a':'missing'})
    def test_review_must_be_independent_and_two_distinct_roots(self):
        self.assertIsNotNone(review_error('a','b','same','same','approve'))
        self.assertIsNotNone(review_error('a','a','one','two','approve'))
        self.assertIsNotNone(review_error('a','b','one','two','unknown'))
        self.assertIsNone(review_error('a','b','one','two','approve'))
