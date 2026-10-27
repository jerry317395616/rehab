import unittest
from rehab.quality_notice_rules import page_url, notice_url, notices, attachments, MAX_HTML
from rehab.quality_discovery_rules import source_url, locator_id, valid_locator

class OfficialNoticeTests(unittest.TestCase):
    notice='https://wjw.xinjiang.gov.cn/hfpc/ylzl/202205/'+'a'*32+'.shtml'
    def test_bounded_fixed_page_and_notice_scope(self):
        self.assertTrue(page_url(1).endswith('/nav_list.shtml'))
        self.assertTrue(page_url(2).endswith('/nav_list_2.shtml'))
        for page in (0,101,True,'2'):
            with self.subTest(page=page), self.assertRaises(ValueError):page_url(page)
        for url in (self.notice+'?q=1',self.notice.replace('wjw.xinjiang.gov.cn','evil.test'),self.notice.replace('https:', 'http:'),self.notice.replace('ylzl','other'),self.notice.replace('.shtml','/../x.shtml')):
            with self.subTest(url=url), self.assertRaises(ValueError):notice_url(url)
    def test_reprint_pdf_canonicalization_and_host_validation(self):
        raw=self.notice.replace('.shtml','/files/2.康复指标（2022年版）.pdf')
        url=source_url(raw);self.assertIn('%E5%BA%B7',url);self.assertEqual(source_url(url),url)
        self.assertTrue(valid_locator(locator_id(url),url))
        for bad in (raw+'?a=1',raw.replace('wjw.xinjiang.gov.cn','evil.test'),raw.replace('.pdf','.doc'),raw.replace('files/','files/%2e%2e%2f'),raw.replace('files/','files/%252e%252e%252f'),raw.replace('wjw.xinjiang.gov.cn','wjw.xinjiang.gov.cn:443')):
            with self.subTest(bad=bad),self.assertRaises(ValueError):source_url(bad)
    def test_listing_only_returns_quality_candidates_from_fixed_column(self):
        html=(f'<a href="{self.notice}" title="康复医学质量指标">x</a><a href="{self.notice}">duplicate</a>'
              '<a href="https://evil.test/hfpc/ylzl/202205/'+'b'*32+'.shtml">康复质量指标</a>'
              '<a href="/hfpc/ylzl/202205/'+'c'*32+'.shtml">普通工作通知</a>').encode()
        self.assertEqual(notices(html,1),[dict(title='康复医学质量指标',url=self.notice)])
    def test_unrecognizable_and_oversize_pages_fail_instead_of_empty_success(self):
        for body in (b'<h1>412 challenge</h1>',b'x'*(MAX_HTML+1),b'\xff'):
            with self.subTest(body=body[:15]),self.assertRaises(ValueError):notices(body,1)
    def test_unrecognizable_notice_page_is_not_empty_success(self):
        with self.assertRaises(ValueError):attachments(b'<h1>challenge</h1>',self.notice)
    def test_only_pdf_attachments_belonging_to_same_notice_are_returned(self):
        raw=('a'*32+'/files/康复.pdf')
        other=('b'*32+'/files/康复.pdf')
        html=f'<meta name="SiteName" content="新疆维吾尔自治区卫生健康委员会"><title>通知</title><a href="{raw}">康复指标</a><a href="{raw}">duplicate</a><a href="{other}">其他通知</a><a href="https://evil.test/a.pdf">恶意</a>'.encode()
        rows=attachments(html,self.notice);self.assertEqual(len(rows),1);self.assertEqual(rows[0]['title'],'康复指标');self.assertTrue(rows[0]['url'].startswith(self.notice.removesuffix('.shtml')+'/files/'))

if __name__=='__main__':unittest.main()
