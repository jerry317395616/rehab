import unittest
from rehab.quality_sx_notice_rules import page_url,listing_url,search_pages,notice_url,notices,attachments,consolidate,compare,SCHEMA
from rehab.quality_discovery_rules import source_url,valid_locator,locator_id
from rehab.quality_auto_rules import initial,add_attachments

ROOT='https://sxwjw.shaanxi.gov.cn'
NOTICE=ROOT+'/sy/tzgg/202610/t20261026_3706764.html'
PDF=ROOT+'/sy/tzgg/202610/P020261026123456789.pdf'
HEAD='<html><head><title>陕西省卫生健康委员会</title></head><body>'
def page(body):return (HEAD+body+'</body></html>').encode()

class RegionalWatchTests(unittest.TestCase):
    def test_fixed_sections_and_page_bounds(self):
        self.assertTrue(page_url('Notices',1).endswith('/sy/tzgg/index.html'))
        self.assertTrue(page_url('Policy',2).endswith('/index_1.html'))
        for args in [('Other',1),('Medical',0),('Policy',3),('Policy',True)]:
            with self.assertRaises(ValueError):page_url(*args)
    def test_historical_query_is_bounded_to_registered_pages(self):
        self.assertEqual(listing_url('Notices',1),ROOT+'/sy/tzgg/index.html')
        self.assertEqual(listing_url('Medical',100),ROOT+'/ywgz/yzyg/gzdt_887/index_99.html')
        self.assertEqual(search_pages('Policy','3','7'),[('Policy',i) for i in range(3,8)])
        for args in [('Other',1,1),('Policy',0,1),('Policy',1,101),('Policy',1,6),('Policy',9,8),('Policy',True,2),('Policy','01','2'),('Policy','1.0','2'),([],1,2)]:
            with self.assertRaises(ValueError):search_pages(*args)
        body=page('<a href="./202610/t20261026_3706764.html">康复医疗质量改进通知</a>')
        self.assertEqual(notices(body,'Notices',7),[dict(title='康复医疗质量改进通知',url=NOTICE)])
        with self.assertRaises(ValueError):page_url('Notices',7)

    def test_notice_host_path_and_real_dates(self):
        self.assertEqual(notice_url(NOTICE),NOTICE)
        for url in (NOTICE+'?x=1',NOTICE.replace('https://','http://'),NOTICE.replace('sxwjw.shaanxi.gov.cn','sxwjw.shaanxi.gov.cn.evil.invalid'),NOTICE.replace('20261026','20260230'),NOTICE.replace('20261026','20260926'),NOTICE.replace('sy/tzgg','other/path')):
            with self.assertRaises(ValueError):notice_url(url)
    def test_page_requires_real_structure_and_only_matching_titles(self):
        body=page('<a href="./202610/t20261026_3706764.html">康复医疗质量改进通知</a><a href="./202610/t20261020_3706000.html">人员公示</a><a href="https://evil.invalid/x">康复</a>')
        self.assertEqual(notices(body,'Notices',1),[dict(title='康复医疗质量改进通知',url=NOTICE)])
        self.assertEqual(notices(page('<a href="./202610/t20261020_3706000.html">人员公示</a>'),'Notices',1),[])
        with self.assertRaises(ValueError):notices(b'<title>blocked</title>','Notices',1)
        with self.assertRaises(ValueError):notices(page('<a href="/broken">康复</a>'),'Notices',1)
    def test_attachment_fixed_host_and_directory(self):
        value=attachments(page('<a href="./P020261026123456789.pdf">附件原文</a><a href="https://evil.invalid/a.pdf">冒充附件</a><a href="../202609/P020260901123456.pdf">其他月份</a>'),NOTICE)
        self.assertEqual(value,[dict(title='附件原文',url=PDF)])
        for url in (PDF+'?download=1',PDF.replace('https://','http://'),PDF.replace('/202610/','/202610/../'),ROOT+'/sy/tzgg/202610/%2e%2e%2fsecret.pdf'):
            with self.assertRaises(ValueError):source_url(url)
        self.assertTrue(valid_locator(locator_id(PDF),PDF))
    def test_baselines_and_auto_extraction_share_verified_source(self):
        rows=consolidate([('Notices',1,[dict(title='康复医疗质量改进通知',url=NOTICE)])])
        self.assertEqual(rows[0]['section'],'Notices');self.assertIsNone(compare(None,rows))
        self.assertEqual(len(compare([],rows)['added']),1)
        state=initial(rows);add_attachments(state,NOTICE,[dict(title='附件',url=PDF)])
        self.assertEqual([t['kind'] for t in state['tasks']],['Notice','PDF'])
        with self.assertRaises(ValueError):add_attachments(state,NOTICE,[dict(title='外部',url=ROOT+'/sy/tzgg/202609/other.pdf')])

if __name__=='__main__':unittest.main()

