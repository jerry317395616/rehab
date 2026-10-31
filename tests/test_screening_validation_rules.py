import unittest
from rehab.screening_validation_rules import admissions,labels,summarize,batch_names,aggregate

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
    def batch(self,name,rows,company='C',rule='R',rule_digest='D'):
        samples=[dict(admission=a,source={'patient':p},match={'state':prediction}) for a,p,prediction,truth in rows]
        refs=[dict(admission=a,reference=truth,basis='TEST reference') for a,p,prediction,truth in rows]
        return dict(name=name,company=company,rule=rule,rule_digest=rule_digest,samples=samples,labels=refs,summary=summarize(samples,refs))
    def test_combined_statistics_use_all_samples_not_average_of_rates(self):
        first=self.batch('A',[('a','p1','Matched','Needed'),('b','p2','NotMatched','Needed')])
        second=self.batch('B',[('c','p3','Matched','Needed'),('d','p4','Matched','Needed'),('e','p5','Matched','Needed'),('f','p6','Unknown','Uncertain')])
        result=aggregate([first,second])
        self.assertEqual((result['sample_size'],result['compared'],result['true_positive'],result['false_negative'],result['excluded_from_comparison']),(6,5,4,1,1))
        self.assertEqual(result['sensitivity'],0.8);self.assertIsNone(result['specificity'])
    def test_combining_refuses_duplicates_mixed_versions_and_altered_results(self):
        a=self.batch('A',[('a','p1','Matched','Needed')]);b=self.batch('B',[('b','p2','NotMatched','Not Needed')])
        for invalid in (b|{'name':'A'},b|{'rule':'other'},b|{'rule_digest':'changed'},b|{'summary':{}},self.batch('B',[('a','p2','Matched','Needed')]),self.batch('B',[('b','p1','Matched','Needed')])):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):aggregate([a,invalid])
    def test_batch_id_selection_is_bounded_and_deterministic(self):
        self.assertEqual(batch_names('["B","A"]'),['A','B'])
        for invalid in ([],['A'],['A','A'],['A']*11,['A\n','B'],None,'bad'):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):batch_names(invalid)
