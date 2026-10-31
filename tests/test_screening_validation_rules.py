import unittest
from rehab.screening_validation_rules import admissions,labels,summarize

class ScreeningValidationTests(unittest.TestCase):
    def test_sample_selection_bounded_and_unique(self):
        self.assertEqual(admissions(['B','A']),['A','B'])
        for value in ([],['A','A'],['A']*51,[None],['A\nB'],'A'):
            with self.subTest(value=value),self.assertRaises(ValueError):admissions(value)
    def test_reference_labels_exact_complete_and_evidenced(self):
        good=[{'admission':'A','reference':'Needed','basis':'actual record'}]
        self.assertEqual(labels(good,['A']),good)
        for value in ([],[good[0]|{'reference':'Yes'}],[good[0]|{'basis':' '}],[good[0]|{'admission':'B'}],[good[0]|{'extra':1}]):
            with self.subTest(value=value),self.assertRaises(ValueError):labels(value,['A'])
    def test_unknowns_never_count_as_negatives(self):
        samples=[{'admission':str(i),'match':{'state':p}} for i,p in enumerate(('Matched','Matched','NotMatched','NotMatched','Unknown','Matched','Closed'))]
        refs=[{'admission':str(i),'reference':p,'basis':'test'} for i,p in enumerate(('Needed','Not Needed','Needed','Not Needed','Needed','Uncertain','Uncertain'))]
        result=summarize(samples,refs)
        self.assertEqual((result['true_positive'],result['false_positive'],result['false_negative'],result['true_negative']),(1,1,1,1))
        self.assertEqual((result['compared'],result['screening_unknown'],result['reference_uncertain'],result['excluded_from_comparison']),(4,2,2,3))
        self.assertEqual((result['sensitivity'],result['specificity'],result['positive_predictive_value']),(0.5,0.5,0.5))
    def test_zero_denominator_is_unknown(self):
        value=summarize([{'admission':'a','match':{'state':'Unknown'}}],[{'admission':'a','reference':'Uncertain'}])
        self.assertIsNone(value['sensitivity']);self.assertIsNone(value['specificity']);self.assertIsNone(value['positive_predictive_value'])
    def test_labels_must_be_aligned_and_states_known(self):
        for samples,refs in (([{'admission':'a','match':{'state':'Matched'}}],[{'admission':'b','reference':'Needed'}]),([{'admission':'a','match':{'state':'Maybe'}}],[{'admission':'a','reference':'Needed'}])):
            with self.assertRaises(ValueError):summarize(samples,refs)
