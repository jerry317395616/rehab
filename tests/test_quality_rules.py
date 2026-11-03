import unittest
from rehab.quality_catalog import VARIABLES,METRICS,PDF_SHA,PDF_URL,NHC_PDF_URL
from rehab.quality_rules import normalize,calculate,frozen_definition
from rehab.census_rules import summarize


def content():
    from rehab.quality_catalog import VERSION
    return dict(schema='rehab-quality-v1',title='TEST',start='2026-10-01',end='2026-10-25',scope='TEST scoped hospital',basis='TEST unique patients; same period',catalog_version=VERSION,source_note='TEST verified ledger',variables={k:dict(value=None,reference='') for k in VARIABLES})


class QualityTests(unittest.TestCase):
    def test_twenty_two_unique_definitions(self):self.assertEqual(len({m['code'] for m in METRICS}),22)
    def test_all_operands_known(self):self.assertTrue(all(m['numerator'] in VARIABLES and m['denominator'] in VARIABLES for m in METRICS))
    def test_missing_never_zero(self):self.assertTrue(all(r['state']=='Missing' and r['result'] is None for r in calculate(normalize(content()))))
    def test_known_zero_requires_source(self):
        c=content();c['variables']['beds_rehab']=dict(value=0,reference='TEST');c['variables']['beds_hospital']=dict(value=100,reference='TEST');self.assertEqual(calculate(normalize(c))[0]['result'],'0.0000')
    def test_zero_denominator_not_zero_percent(self):
        c=content();c['variables']['beds_rehab']=dict(value=0,reference='TEST');c['variables']['beds_hospital']=dict(value=0,reference='TEST');self.assertEqual(calculate(normalize(c))[0]['state'],'NoBase')
    def test_staffing_ratio_is_not_percentage(self):
        c=content();c['variables']['beds_rehab']=dict(value=20,reference='TEST');c['variables']['physicians']=dict(value=5,reference='TEST');self.assertEqual(calculate(normalize(c))[1]['result'],'0.2500')
    def test_adl_denominator_all_inpatients(self):
        c=content();c['variables']['inpatients']=dict(value=10,reference='TEST');c['variables']['adl_all']=dict(value=2,reference='TEST');self.assertEqual(calculate(normalize(c))[7]['result'],'20.0000')
    def test_early_denominator_hospital(self):self.assertEqual(METRICS[4]['denominator'],'stroke_hospital')
    def test_subset_constraint(self):
        c=content();c['variables']['inpatients']=dict(value=1,reference='TEST');c['variables']['adl_all']=dict(value=2,reference='TEST')
        with self.assertRaises(ValueError):normalize(c)
    def test_ref_required(self):
        c=content();c['variables']['ivg']['value']=0
        with self.assertRaises(ValueError):normalize(c)
    def test_boolean_decimal_negative_rejected(self):
        for value in (True,1.1,-1,'3'):
            c=content();c['variables']['ivg']=dict(value=value,reference='TEST')
            with self.assertRaises(ValueError):normalize(c)
    def test_extra_data_rejected(self):
        c=content();c['variables']['unknown']=dict(value=0,reference='TEST')
        with self.assertRaises(ValueError):normalize(c)
    def test_invalid_period(self):
        c=content();c['end']='2026-09-01'
        with self.assertRaises(ValueError):normalize(c)
    def test_definition_pins_original(self):self.assertEqual(frozen_definition()['source_sha256'],PDF_SHA)
    def test_national_original_is_a_separate_check_not_a_frozen_source_rewrite(self):
        self.assertEqual(frozen_definition()['source_pdf'],PDF_URL)
        self.assertNotEqual(NHC_PDF_URL,PDF_URL)
        self.assertEqual(NHC_PDF_URL,'https://www.nhc.gov.cn/cms-search/downFiles/5953de87ca0c4a1ab921dc68af92c1f8.pdf')
    def test_census_deduplicates_patient_within_each_dimension(self):
        match=dict(state='Matched',risk='High',region='UpperLimb',disease_group='TEST')
        s=summarize([dict(patient='TEST-P1',state='Matched',department='TEST',matches=[match,match]),dict(patient='TEST-P2',state='Unknown',department='',matches=[])])
        self.assertEqual(s['patients'],2);self.assertEqual(s['regions']['UpperLimb'],1);self.assertEqual(s['states']['Unknown'],1)


if __name__=='__main__':unittest.main()
