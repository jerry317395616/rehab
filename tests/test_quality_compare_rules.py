import unittest
from rehab.quality_compare_rules import compare, index, section


def pages(*values):
    return {'total_pages': len(values), 'pages': [{'page': i + 1, 'text': text} for i, text in enumerate(values)]}


class QualityComparisonTests(unittest.TestCase):
    def test_same_code_with_changed_definition_is_not_reported_equal(self):
        old = pages('一、早期介入率（REH-ER-01）\n定义：48 小时\n二、床位占比（REH-RES-01）\n定义：旧值')
        new = pages('一、早期介入率（REH-ER-01）\n定义：24 小时\n二、床位占比（REH-RES-01）\n定义：旧值')
        rows = {r['code']: r for r in compare(old, new)['rows']}
        self.assertEqual(rows['REH-ER-01']['state'], 'TextChanged')
        self.assertEqual(rows['REH-RES-01']['state'], 'TextEqual')
        detail = section(old, new, 'REH-ER-01')
        self.assertIn('48 小时', detail['left']['text']); self.assertIn('24 小时', detail['right']['text'])

    def test_missing_code_is_only_not_recognized_not_a_policy_removal(self):
        a = pages('一、床位占比（REH-RES-01）\n定义')
        b = pages('二、治疗人数（REH-HR-03）\n定义')
        result = {x['code']: x['state'] for x in compare(a, b)['rows']}
        self.assertEqual(result, {'REH-HR-03': 'OnlyRight', 'REH-RES-01': 'OnlyLeft'})
        self.assertIsNone(section(a, b, 'REH-RES-01')['right'])

    def test_blank_page_prevents_assertions_for_missing_or_cross_page_section(self):
        a = pages('一、床位占比（REH-RES-01）\n定义', '', '二、治疗（REH-HR-03）\n定义')
        b = pages('一、床位占比（REH-RES-01）\n定义\n二、治疗（REH-HR-03）\n定义\n三、评估（REH-EVA-01）\n定义')
        result = {x['code']: x['state'] for x in compare(a, b)['rows']}
        self.assertEqual(result['REH-RES-01'], 'Uncertain')
        self.assertEqual(result['REH-EVA-01'], 'Uncertain')
        self.assertEqual(index(a)['sections']['REH-RES-01']['reason'], 'BlankPage')

    def test_duplicate_headers_and_plain_references_are_uncertain(self):
        doc = pages('标题（REH-RES-01）\n定义\n再次引用（REH-RES-01）\n文本\n仅参考 REH-HR-01')
        value = index(doc)['sections']
        self.assertEqual(value['REH-RES-01']['reason'], 'AmbiguousHeader')
        self.assertEqual(value['REH-HR-01']['reason'], 'AmbiguousHeader')
        self.assertTrue(all(r['state'] == 'Uncertain' for r in compare(doc, doc)['rows']))

    def test_invalid_pages_and_unbounded_sections_fail_closed(self):
        with self.assertRaises(ValueError): index({'total_pages': 2, 'pages': [{'page': 2, 'text': 'x'}]})
        with self.assertRaises(ValueError): section(pages('x'), pages('x'), 'REH-X-01')
        with self.assertRaises(ValueError): section(pages('x'), pages('x'), '../bad')
        long = pages('标题（REH-RES-01）\n' + 'x' * 20001)
        self.assertEqual(index(long)['sections']['REH-RES-01']['reason'], 'SectionTooLong')


if __name__ == '__main__': unittest.main()
