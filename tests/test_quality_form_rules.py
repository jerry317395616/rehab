import copy
import unittest

from rehab.quality_catalog import METRICS, PDF_SHA, VARIABLES
from rehab.quality_form_rules import exact_reference, hints
from rehab.quality_rules import frozen_definition
from rehab.quality_version_rules import normalize_definition


def pages(*values):
    return {'total_pages': len(values), 'pages': [{'page': i + 1, 'text': text} for i, text in enumerate(values)]}


class QualityFormRulesTests(unittest.TestCase):
    def test_titles_and_pages_are_only_hints_without_formula(self):
        source = pages('一、康复医学科床位占比（REH-RES-01）\n定义：说明\n（二）肩痛发生率（REH-AE-01）\n定义：说明')
        rows = {r['code']: r for r in hints(source)['rows']}
        self.assertEqual(rows['REH-RES-01']['title'], '康复医学科床位占比')
        self.assertEqual(rows['REH-AE-01']['title'], '肩痛发生率')
        self.assertEqual(rows['REH-AE-01']['page'], 1)
        self.assertNotIn('unit', rows['REH-AE-01']); self.assertNotIn('numerator', rows['REH-AE-01'])

    def test_ambiguous_or_blank_sections_do_not_guess_title_or_page(self):
        source = pages('指标（REH-RES-01）\n内容', '', '下一项（REH-HR-01）\n定义')
        result = hints(source); rows = {r['code']: r for r in result['rows']}
        self.assertEqual(rows['REH-RES-01']['reason'], 'BlankPage')
        self.assertEqual(rows['REH-RES-01']['title'], ''); self.assertIsNone(rows['REH-RES-01']['page'])
        self.assertEqual(result['blank_pages'], [2])
        duplicate = pages('指标（REH-RES-01）\n定义\n再次（REH-RES-01）\n定义')
        self.assertEqual(hints(duplicate)['rows'][0]['reason'], 'AmbiguousHeader')

    def test_exact_reference_only_and_no_implicit_effective_dates(self):
        source = dict(name='TEST', sha256=PDF_SHA, source_url='https://example.invalid/source.pdf', total_pages=11)
        result = exact_reference(source, frozen_definition())
        self.assertEqual(len(result['metrics']), 22); self.assertEqual(len(result['variables']), 31)
        self.assertNotIn('valid_from', result); self.assertNotIn('valid_to', result); self.assertNotIn('version', result)
        self.assertIn(['stroke', 'inpatients'], result['subsets'])
        result['variables']['stroke'] = 'changed'; self.assertEqual(VARIABLES['stroke'], '康复医学科同期脑卒中住院患者数')
        with self.assertRaises(ValueError): exact_reference({**source, 'sha256': 'f' * 64}, frozen_definition())

    def test_exact_reference_preserves_reviewed_decimal_metadata(self):
        source=dict(name='TEST',sha256='a'*64,source_url='https://example.invalid/source.pdf',total_pages=1)
        draft=dict(version='TEST',valid_from='2027-01-01',valid_to='2027-12-31',variables={'days':'TEST days','people':'TEST people'},decimal_variables=['days'],metrics=[dict(code='TEST-01',title='TEST average',numerator='days',denominator='people',unit='天/人',page=1)])
        definition=normalize_definition(draft,source);result=exact_reference(source,definition)
        self.assertEqual(result['decimal_variables'],['days']);self.assertEqual(result['metrics'][0]['unit'],'天/人')
    def test_builtin_cross_population_constraints_only_for_matching_source_and_labels(self):
        value = dict(version='TEST', valid_from='2027-01-01', valid_to='2027-12-31', variables=copy.deepcopy(VARIABLES), metrics=copy.deepcopy(METRICS))
        source = dict(name='TEST', sha256=PDF_SHA, source_url='https://example.invalid/source.pdf', total_pages=11)
        verified = normalize_definition(value, source)
        self.assertIn(['stroke', 'inpatients'], verified['subsets'])
        other = normalize_definition(value, {**source, 'sha256': 'f' * 64})
        self.assertNotIn(['stroke', 'inpatients'], other['subsets'])
        value['variables']['stroke'] = 'TEST different definition'
        changed = normalize_definition(value, source)
        self.assertNotIn(['stroke', 'inpatients'], changed['subsets'])


if __name__ == '__main__': unittest.main()
