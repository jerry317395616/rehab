import copy,unittest
from rehab.quality_version_rules import normalize_definition,period_allowed
from rehab.quality_rules import normalize,calculate,frozen_definition

SOURCE=dict(name='TEST-source',sha256='a'*64,source_url='https://www.nhc.gov.cn/cms-search/downFiles/'+'a'*32+'.pdf',total_pages=11)
def sample():
    return dict(version='TEST-2027-v1',valid_from='2027-01-01',valid_to='2027-12-31',variables={'count':'TEST 计数','total':'TEST 总数'},metrics=[dict(code='TEST-01',title='TEST 指标',numerator='count',denominator='total',unit='%',page=3)])
def content(d):
    return dict(schema='rehab-quality-v1',title='TEST',start='2027-01-01',end='2027-01-31',scope='TEST scope',basis='TEST distinct',catalog_version=d['version'],source_note='TEST',variables={'count':{'value':2,'reference':'TEST'},'total':{'value':4,'reference':'TEST'}})
class QualityVersionTests(unittest.TestCase):
    def test_explicit_definition_calculates_and_retains_source(self):
        d=normalize_definition(sample(),SOURCE);v=normalize(content(d),d)
        self.assertEqual(calculate(v,d)[0]['result'],'50.0000');self.assertEqual(d['source_sha256'],SOURCE['sha256']);self.assertEqual(d['source_candidate'],'TEST-source')
    def test_percent_prevents_numerator_exceeding_denominator(self):
        d=normalize_definition(sample(),SOURCE);v=content(d);v['variables']['count']['value']=5
        with self.assertRaises(ValueError):normalize(v,d)
    def test_ratio_per_bed_can_exceed_denominator(self):
        v=sample();v['metrics'][0]['unit']='X:1';d=normalize_definition(v,SOURCE);c=content(d);c['variables']['count']['value']=5
        self.assertEqual(calculate(normalize(c,d),d)[0]['result'],'1.2500')
    def test_average_totals_are_not_percentage_subsets(self):
        for unit in ('次/人','天/人'):
            with self.subTest(unit=unit):
                v=sample();v['metrics'][0]['unit']=unit;d=normalize_definition(v,SOURCE);c=content(d)
                c['variables']['count']['value']=11;c['variables']['total']['value']=4
                self.assertEqual(d['subsets'],[])
                self.assertEqual(calculate(normalize(c,d),d)[0]['result'],'2.7500')
                c['variables']['count']['value']=0
                self.assertEqual(calculate(normalize(c,d),d)[0]['result'],'0.0000')
                c['variables']['total']['value']=0
                self.assertEqual(calculate(normalize(c,d),d)[0]['state'],'NoBase')
                c['variables']['total']={'value':None,'reference':''}
                self.assertEqual(calculate(normalize(c,d),d)[0]['state'],'Missing')
    def test_unrecognized_unit_never_falls_back_to_ratio(self):
        d=normalize_definition(sample(),SOURCE);d['metrics'][0]['unit']='小时'
        with self.assertRaises(ValueError):calculate(content(d),d)
    def test_decimal_days_are_exact_reviewed_and_canonical(self):
        v=sample();v['metrics'][0]['unit']='天/人';v['decimal_variables']=['count']
        d=normalize_definition(v,SOURCE);self.assertEqual(d['decimal_variables'],['count'])
        c=content(d);c['variables']['count']['value']='00011.250000000';c['variables']['total']['value']=4
        result=normalize(c,d);self.assertEqual(result['variables']['count']['value'],'11.25')
        row=calculate(result,d)[0];self.assertEqual((row['n'],row['d'],row['result']),('11.25',4,'2.8125'))
        for x in (True,1.25,-1,'-0.1','1e2','NaN','1.0000000001','100000000.1',' 1.2 ','','0x10'):
            c['variables']['count']['value']=x
            with self.subTest(x=x),self.assertRaises(ValueError):normalize(c,d)
        c['variables']['count']['value']='0.000000001';self.assertEqual(normalize(c,d)['variables']['count']['value'],'0.000000001')
        c['variables']['count']['value']='0.000';self.assertEqual(normalize(c,d)['variables']['count']['value'],'0')
        c['variables']['count']['value']=None;self.assertEqual(calculate(normalize(c,d),d)[0]['state'],'Missing')
        c['variables']['count']['value']='1.5';c['variables']['total']['value']=0;self.assertEqual(calculate(normalize(c,d),d)[0]['state'],'NoBase')
    def test_decimal_metadata_cannot_be_used_for_counts_or_percent(self):
        for unit,key in [('%','count'),('次/人','count'),('天/人','total')]:
            v=sample();v['metrics'][0]['unit']=unit;v['decimal_variables']=[key]
            with self.subTest(unit=unit,key=key),self.assertRaises(ValueError):normalize_definition(v,SOURCE)
        v=sample();v['metrics'][0]['unit']='天/人'
        for keys in (['unknown'],['count','count'],[{}],'count'):
            v['decimal_variables']=keys
            with self.subTest(keys=keys),self.assertRaises(ValueError):normalize_definition(v,SOURCE)
        d=normalize_definition(sample(),SOURCE);c=content(d);c['variables']['count']['value']='1.5'
        with self.assertRaises(ValueError):normalize(c,d)
    def test_forged_decimal_metadata_cannot_reinterpret_denominator(self):
        d=normalize_definition(sample(),SOURCE);d['decimal_variables']=['total'];c=content(d);c['variables']['total']['value']='0'
        with self.assertRaises(ValueError):normalize(c,d)
    def test_period_is_inclusive_and_cannot_cross_version(self):
        d=normalize_definition(sample(),SOURCE)
        self.assertTrue(period_allowed(d,'2027-01-01','2027-12-31'))
        self.assertFalse(period_allowed(d,'2026-12-31','2027-01-01'))
        self.assertFalse(period_allowed(d,'2027-12-31','2028-01-01'))
        self.assertTrue(period_allowed(frozen_definition(),'1999-01-01','1999-01-02'))
    def test_invalid_schema_and_unsupported_units_rejected(self):
        for mutate in (lambda x:x.update(version='CN-NHC-REH-2022-v1'),lambda x:x.update(version='x/../bad'),lambda x:x['metrics'][0].update(unit='days'),lambda x:x['metrics'][0].update(page=12),lambda x:x['metrics'][0].update(numerator='missing'),lambda x:x['variables'].update(unused='unused'),lambda x:x.update(valid_to='2026-12-31'),lambda x:x['metrics'].append(copy.deepcopy(x['metrics'][0]))):
            v=sample();mutate(v)
            with self.assertRaises(ValueError):normalize_definition(v,SOURCE)
    def test_page_must_be_integer_not_boolean(self):
        v=sample();v['metrics'][0]['page']=True
        with self.assertRaises(ValueError):normalize_definition(v,SOURCE)
    def test_existing_frozen_definition_unchanged(self):
        self.assertEqual(frozen_definition()['version'],'CN-NHC-REH-2022-v1');self.assertEqual(len(frozen_definition()['metrics']),22)
if __name__=='__main__':unittest.main()
