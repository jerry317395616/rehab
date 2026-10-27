import unittest
from unittest.mock import patch
from rehab.quality_discovery_rules import document_id, source_url, locator_id, valid_locator, source_type, parse_pdf, MAX_BYTES

class DiscoveryTests(unittest.TestCase):
    def test_fixed_host_and_opaque_identifier(self):
        self.assertEqual(source_url('a'*32), 'https://www.nhc.gov.cn/cms-search/downFiles/'+'a'*32+'.pdf')
        for bad in ('../'+'a'*32, 'A'*32, 'g'*32, 'a'*32+'?x=1', 'https://evil.test/', '', None):
            with self.assertRaises(ValueError): document_id(bad)
    def test_official_new_path_is_canonical_and_id_verified(self):
        raw='https://www.nhc.gov.cn/yzygj/c100068/202603/'+'a'*32+'/files/2026年度目标.pdf'
        url=source_url(raw)
        self.assertIn('%E5%B9%B4',url)
        self.assertEqual(source_url(url),url)
        identifier=locator_id(url)
        self.assertTrue(valid_locator(identifier,url))
        self.assertFalse(valid_locator(identifier,source_url(raw.replace('2026','2027',1))))
        self.assertEqual(locator_id('a'*32),'a'*32)
    def test_arbitrary_host_query_credentials_traversal_and_double_encoding_rejected(self):
        root='https://www.nhc.gov.cn/yzygj/c100068/202603/'+'a'*32+'/files/'
        values=['https://evil.test/yzygj/c100068/202603/'+'a'*32+'/files/a.pdf',root+'a.pdf?x=1',root+'a.pdf#foo',root+'%2e%2e%2fa.pdf',root+'%252e%252e%252fa.pdf',root+'a%5cb.pdf','https://www.nhc.gov.cn:443/yzygj/c100068/202603/'+'a'*32+'/files/a.pdf','https://www.nhc.gov.cn@evil.test/yzygj/c100068/202603/'+'a'*32+'/files/a.pdf',root+'a%00.pdf',root+'a.txt']
        for bad in values:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):source_url(bad)
    def test_candidate_categories_are_explicit(self):
        self.assertEqual(source_type(None),'Unclassified')
        self.assertEqual(source_type('Annual Goal'),'Annual Goal')
        with self.assertRaises(ValueError):source_type('Admin Override')
    def test_annual_goal_codes_are_separate_from_indicator_comparison(self):
        pages=[{'page':1,'text':'PIT-2026-12 REH-RES-01'}]
        with patch('rehab.quality_discovery_rules.pdf_info',return_value=(1,1,1)), patch('rehab.quality_discovery_rules.extract',return_value={'pages':pages}):
            result=parse_pdf(b'%PDF-test')
        self.assertEqual(result['annual_goals'],[{'code':'PIT-2026-12','pages':[1]}])
        self.assertEqual(result['candidate_only'],[])
    def test_large_chunk_splits_only_size_errors(self):
        def batch(data,first,last):
            if last-first>0:raise ValueError('本次提取内容过长或包含无效字符，请缩小页码范围。')
            return {'pages':[{'page':first,'text':'ok'}]}
        with patch('rehab.quality_discovery_rules.pdf_info',return_value=(1,1,2)),patch('rehab.quality_discovery_rules.extract',side_effect=batch):
            self.assertEqual([x['page'] for x in parse_pdf(b'%PDF-test')['pages']],[1,2])
        with patch('rehab.quality_discovery_rules.pdf_info',return_value=(1,1,2)),patch('rehab.quality_discovery_rules.extract',side_effect=ValueError('invalid')) as ex:
            with self.assertRaises(ValueError):parse_pdf(b'%PDF-test')
            self.assertEqual(ex.call_count,1)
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
        with patch('rehab.quality_discovery_rules.pdf_info',return_value=(1,1,61)):
            with self.assertRaises(ValueError):parse_pdf(b'%PDF-test')
    def test_batches_ten_pages(self):
        def batch(data,first,last): return {'pages':[{'page':n,'text':'test'} for n in range(first,last+1)]}
        with patch('rehab.quality_discovery_rules.pdf_info',return_value=(1,1,11)), patch('rehab.quality_discovery_rules.extract',side_effect=batch) as extract:
            result=parse_pdf(b'%PDF-test')
        self.assertEqual(len(result['pages']),11)
        self.assertEqual([(c.args[1],c.args[2]) for c in extract.call_args_list],[(1,10),(11,11)])

if __name__ == '__main__': unittest.main()
