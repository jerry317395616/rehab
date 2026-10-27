import unittest
from rehab.quality_watch_rules import consolidate, compare

def notice(key,title='康复指标'):
    return dict(url='https://wjw.xinjiang.gov.cn/hfpc/ylzl/202601/'+key*32+'.shtml',title=title)

class WatchComparisonTests(unittest.TestCase):
    def test_initial_baseline_does_not_claim_new_items(self):
        current=consolidate([(1,[notice('a')])]);self.assertIsNone(compare(None,current))
    def test_deduplicates_pages_and_preserves_first_page(self):
        row=notice('a');self.assertEqual(consolidate([(1,[row]),(2,[row])]),[dict(**row,page=1)])
        with self.assertRaises(ValueError):consolidate([(1,[row]),(2,[notice('a','另一标题')])])
    def test_detects_added_and_retitle_and_only_leaving_scope(self):
        old=consolidate([(1,[notice('a'),notice('b'),notice('c')])])
        current=consolidate([(1,[notice('a','标题修订'),notice('b'),notice('d')])])
        result=compare(old,current)
        self.assertEqual([x['url'] for x in result['added']],[notice('d')['url']])
        self.assertEqual(result['retitled'][0]['previous_title'],'康复指标')
        self.assertEqual([x['url'] for x in result['outside']],[notice('c')['url']])
    def test_moving_between_pages_is_not_a_new_notice(self):
        before=consolidate([(1,[notice('a')])]);after=consolidate([(2,[notice('a')])])
        self.assertEqual(compare(before,after),dict(added=[],retitled=[],outside=[]))
    def test_invalid_urls_and_unexpected_pages_fail_closed(self):
        with self.assertRaises(ValueError):consolidate([(4,[notice('a')])])
        with self.assertRaises(ValueError):consolidate([(1,[dict(url='https://evil.test/',title='康复')])])
        with self.assertRaises(ValueError):consolidate([(1,[dict(**notice('a'),other='x')])])

if __name__=='__main__':unittest.main()
