import unittest
from unittest.mock import patch
from rehab.quality_discovery_rules import document_id, source_url, parse_pdf, MAX_BYTES

class DiscoveryTests(unittest.TestCase):
    def test_fixed_host_and_opaque_identifier(self):
        self.assertEqual(source_url('a'*32), 'https://www.nhc.gov.cn/cms-search/downFiles/'+'a'*32+'.pdf')
        for bad in ('../'+'a'*32, 'A'*32, 'g'*32, 'a'*32+'?x=1', 'https://evil.test/', '', None):
            with self.assertRaises(ValueError): document_id(bad)
    def test_page_citations_and_code_difference_are_only_candidates(self):
        pages=[{'page':1,'text':'标题 REH-RES-01 和 REH-NEW-33'}, {'page':2,'text':'REH-RES-01 后续定义'}]
        with patch('rehab.quality_discovery_rules.pdf_info',return_value=(1,1,2)), patch('rehab.quality_discovery_rules.extract',return_value={'pages':pages}):
            found=parse_pdf(b'%PDF-test')
        self.assertEqual(found['codes'],[{'code':'REH-NEW-33','pages':[1]},{'code':'REH-RES-01','pages':[1,2]}])
        self.assertEqual(found['candidate_only'],['REH-NEW-33'])
        self.assertNotIn('REH-RES-01',found['baseline_only'])
        self.assertEqual(found['pages'],pages)
    def test_scans_not_mistaken_for_empty_complete_extraction(self):
        with patch('rehab.quality_discovery_rules.pdf_info',return_value=(1,1,1)), patch('rehab.quality_discovery_rules.extract',return_value={'pages':[{'page':1,'text':''}]}):
            self.assertEqual(parse_pdf(b'%PDF-test')['empty_pages'],[1])
    def test_limits(self):
        with self.assertRaises(ValueError): parse_pdf(b'x'*(MAX_BYTES+1))
        with patch('rehab.quality_discovery_rules.pdf_info',return_value=(1,1,31)):
            with self.assertRaises(ValueError):parse_pdf(b'%PDF-test')
    def test_batches_ten_pages(self):
        def batch(data,first,last): return {'pages':[{'page':n,'text':'test'} for n in range(first,last+1)]}
        with patch('rehab.quality_discovery_rules.pdf_info',return_value=(1,1,11)), patch('rehab.quality_discovery_rules.extract',side_effect=batch) as extract:
            result=parse_pdf(b'%PDF-test')
        self.assertEqual(len(result['pages']),11)
        self.assertEqual([(c.args[1],c.args[2]) for c in extract.call_args_list],[(1,10),(11,11)])

if __name__ == '__main__': unittest.main()
