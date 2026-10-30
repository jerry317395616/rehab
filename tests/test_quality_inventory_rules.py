import copy
import unittest
from rehab.quality_inventory_rules import normalize,validate

class InventoryRulesTests(unittest.TestCase):
    def setUp(self):
        self.reports=[dict(name='TEST-R2',content_digest='a'*64,definition_digest='b'*64),dict(name='TEST-R1',content_digest='c'*64,definition_digest='d'*64)]
        self.criteria=dict(standard_title='TEST standard',standard_version='2026',standard_reference='TEST reference',criteria=[dict(code='A',title='TEST criterion',reference='page 1',report_names=['TEST-R2'],note='')])
    def test_freezes_sorted_reports_and_independent_criteria(self):
        value=normalize('TEST company',self.reports,self.criteria)
        self.assertEqual([r['name'] for r in value['reports']],['TEST-R1','TEST-R2'])
        self.assertEqual(validate(value,'TEST company'),value)
        self.assertEqual(value['criteria']['criteria'][0]['report_names'],['TEST-R2'])
    def test_invalid_or_unselected_sources_fail_closed(self):
        for change in ('unselected','duplicate','invalid_digest','missing_digest','extra','wrong_company','tampered_order'):
            reports=copy.deepcopy(self.reports);criteria=copy.deepcopy(self.criteria)
            if change=='unselected':criteria['criteria'][0]['report_names']=['TEST-OTHER']
            if change=='duplicate':reports.append(copy.deepcopy(reports[0]))
            if change=='invalid_digest':reports[0]['content_digest']='0'*63
            if change=='missing_digest':del reports[0]['definition_digest']
            if change=='extra':reports[0]['extra']='x'
            with self.subTest(change=change),self.assertRaises(ValueError):
                value=normalize('TEST company',reports,criteria)
                if change=='wrong_company':validate(value,'OTHER')
                if change=='tampered_order':value['reports'].reverse();validate(value,'TEST company')

if __name__=='__main__':unittest.main()
