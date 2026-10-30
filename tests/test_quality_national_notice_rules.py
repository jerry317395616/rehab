import unittest
from rehab.quality_auto_rules import initial,add_attachments,final_status,outcome
from rehab.quality_national_notice_rules import PAGES,listing_url,notice_url,notices,attachments,consolidate,compare

class NationalNoticeTests(unittest.TestCase):
    def setUp(self):
        self.notice='https://www.nhc.gov.cn/yzygj/c100068/202205/164e6556f6d34c33a3344fec9a2c5074.shtml'
        self.pdf='https://www.nhc.gov.cn/yzygj/c100068/202205/164e6556f6d34c33a3344fec9a2c5074/files/test.pdf'
        self.legacy='https://www.nhc.gov.cn/cms-search/downFiles/5953de87ca0c4a1ab921dc68af92c1f8.pdf'
    def html(self,body):return ('<html><title>国家卫生健康委员会</title>'+body+'</html>').encode()
    def test_registered_lists_and_untrusted_urls(self):
        self.assertEqual(len(PAGES),4);self.assertTrue(listing_url('Regulations',2).endswith('/list_2.shtml'))
        self.assertTrue(listing_url('Medical Policy',1).endswith('/new_list.shtml'))
        for value in (self.notice+'?x=1',self.notice.replace('www.nhc.gov.cn','www.nhc.gov.cn.evil.test'),self.notice.replace('https://','http://'),self.notice.replace('202205','2022%2f'),self.notice+'#x'):
            with self.subTest(value=value),self.assertRaises(ValueError):notice_url(value)
        for page in (True,0,4):
            with self.subTest(page=page),self.assertRaises(ValueError):listing_url('Regulations',page)
    def test_observations_fail_closed_and_deduplicate_across_sections(self):
        body=self.html('<a href="'+self.notice+'">TEST 康复质控指标</a><a href="'+self.notice+'">TEST 康复质控指标</a>')
        rows=notices(body,'Regulations',1);self.assertEqual(len(rows),1)
        found=consolidate([('Regulations',1,rows),('Medical Policy',1,rows)])
        self.assertEqual(len(found),1);self.assertEqual(len(found[0]['origins']),2)
        self.assertEqual(compare([],found)['added'],found)
        with self.assertRaises(ValueError):notices(b'<html>HTTP 412</html>','Regulations',1)
        with self.assertRaises(ValueError):consolidate([('Regulations',1,rows),('Medical Policy',1,[dict(url=self.notice,title='Other')])])
    def test_only_same_notice_or_explicit_official_legacy_pdf(self):
        other='https://www.nhc.gov.cn/yzygj/c100068/202205/'+'1'*32+'/files/wrong.pdf'
        body=self.html(''.join('<a href="'+url+'">TEST attachment</a>' for url in (self.pdf,self.legacy,other,'https://evil.test/x.pdf')))
        rows=attachments(body,self.notice);self.assertEqual({r['url'] for r in rows},{self.pdf,self.legacy})
        state=initial([dict(url=self.notice,title='TEST 康复')],source_incomplete=True)
        add_attachments(state,self.notice,rows)
        for task in state['tasks']:outcome(task,True,evidence='TEST')
        self.assertEqual(final_status(state),'Partial')
        with self.assertRaises(ValueError):add_attachments(initial([dict(url=self.notice,title='TEST 康复')]),self.notice,[dict(url=other,title='wrong')])
    def test_empty_successful_page_is_not_accepted(self):
        with self.assertRaises(ValueError):notices(self.html('<p>empty</p>'),'Regulations',1)

if __name__=='__main__':unittest.main()
