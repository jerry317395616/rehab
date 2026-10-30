import copy,unittest
from rehab.quality_data_rules import new_data
from rehab.quality_mapping_rules import SCHEMA,normalize_mapping,validate_mapping,mapped_report_content
from rehab.quality_rules import calculate,frozen_definition
from rehab.quality_version_rules import normalize_definition

class QualityMappingTests(unittest.TestCase):
    def setUp(self):
        candidate=dict(name='TEST-CANDIDATE',sha256='a'*64,source_url='https://example.invalid/source.pdf',total_pages=1)
        self.catalog=normalize_definition(dict(version='TEST-NEW',valid_from='2027-01-01',valid_to='2027-12-31',variables={'numerator':'测试分子','denominator':'测试分母'},metrics=[dict(code='TEST-01',title='测试指标',numerator='numerator',denominator='denominator',unit='%',page=1)]),candidate)
        self.source=frozen_definition()
        self.draft=dict(schema=SCHEMA,purpose='TEST 人工核对统计范围',bindings={'numerator':dict(source='beds_rehab',rationale='TEST 逐项核对依据'),'denominator':dict(source='beds_hospital',rationale='TEST 逐项核对依据')})
        self.data=new_data('TEST-COMPANY','2027-01-01','2027-01-31','Admissions',None,'2027-02-01 00:00:00',[],None,'TEST 覆盖依据',True)
        self.data['summary']['variables']['beds_rehab']['value']=0
        self.data['summary']['variables']['beds_hospital']['value']=10

    def mapping(self):return normalize_mapping(self.draft,'TEST-COMPANY','TEST-CATALOG',self.catalog,self.source)
    def render(self,mapping=None,data=None,catalog=None):
        return mapped_report_content(data or self.data,'TEST-DATA','f'*64,'TEST-MAP',mapping or self.mapping(),'TEST-CATALOG',catalog or self.catalog)

    def test_explicit_mapping_preserves_zero_and_provenance(self):
        mapping=self.mapping();value=self.render(mapping)
        self.assertEqual(value['catalog_version'],'TEST-NEW')
        self.assertEqual(value['variables']['numerator']['value'],0)
        self.assertEqual(value['variables']['denominator']['value'],10)
        self.assertIn('beds_rehab',value['variables']['numerator']['reference'])
        self.assertIn('TEST-MAP',value['variables']['numerator']['reference'])
        self.assertEqual(calculate(value,self.catalog)[0]['result'],'0.0000')
        self.assertEqual(mapping['bindings']['numerator']['source_label'],self.source['variables']['beds_rehab'])

    def test_unknown_never_becomes_zero_and_zero_denominator_is_distinct(self):
        self.data['summary']['variables']['beds_rehab']['value']=None
        value=self.render();self.assertIsNone(value['variables']['numerator']['value'])
        self.assertEqual(calculate(value,self.catalog)[0]['state'],'Missing')
        self.data['summary']['variables']['beds_rehab']['value']=0
        self.data['summary']['variables']['beds_hospital']['value']=0
        self.assertEqual(calculate(self.render(),self.catalog)[0]['state'],'NoBase')

    def test_each_binding_must_be_known_complete_and_explained(self):
        for mutation in ('missing','extra','unknown','blank','extra_field'):
            draft=copy.deepcopy(self.draft)
            if mutation=='missing':del draft['bindings']['numerator']
            if mutation=='extra':draft['bindings']['extra']=draft['bindings']['numerator']
            if mutation=='unknown':draft['bindings']['numerator']['source']='invented_count'
            if mutation=='blank':draft['bindings']['numerator']['rationale']=' '
            if mutation=='extra_field':draft['bindings']['numerator']['literal_value']=0
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):normalize_mapping(draft,'TEST-COMPANY','TEST-CATALOG',self.catalog,self.source)

    def test_definition_company_and_mapping_tampering_are_detected(self):
        mapping=self.mapping()
        for mutation in ('label','digest','company','catalog','binding','extra'):
            value=copy.deepcopy(mapping)
            if mutation=='label':value['bindings']['numerator']['source_label']='错误名称'
            if mutation=='digest':value['source_definition_digest']='0'*64
            if mutation=='company':value['company']='OTHER'
            if mutation=='catalog':value['catalog']='OTHER'
            if mutation=='binding':value['bindings']['numerator']['source']='beds_hospital'
            if mutation=='extra':value['approved']=True
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):validate_mapping(value,'TEST-COMPANY','TEST-CATALOG',self.catalog,self.source)
        other=copy.deepcopy(self.catalog);other['variables']['numerator']='其他口径'
        with self.assertRaises(ValueError):self.render(mapping,catalog=other)

    def test_scope_period_and_source_definition_must_remain_valid(self):
        for mutation in ('company','period','source_definition','schema','missing_variable','bad_value','bad_digest'):
            data=copy.deepcopy(self.data);argument='f'*64
            if mutation=='company':data['company']='OTHER'
            if mutation=='period':data['start']='2028-01-01';data['end']='2028-01-31'
            if mutation=='source_definition':data['definition']['variables']['beds_rehab']='其他来源'
            if mutation=='schema':data['schema']='unknown'
            if mutation=='missing_variable':del data['summary']['variables']['beds_rehab']
            if mutation=='bad_value':data['summary']['variables']['beds_rehab']['value']=True
            if mutation=='bad_digest':argument='not-a-digest'
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):mapped_report_content(data,'TEST-DATA',argument,'TEST-MAP',self.mapping(),'TEST-CATALOG',self.catalog)

    def test_integer_count_dataset_cannot_be_mapped_to_decimal_total_days(self):
        candidate=dict(name='TEST-CANDIDATE',sha256='a'*64,source_url='https://example.invalid/source.pdf',total_pages=1)
        catalog=normalize_definition(dict(version='TEST-NEW',valid_from='2027-01-01',valid_to='2027-12-31',variables={'numerator':'测试总天数','denominator':'测试人数'},decimal_variables=['numerator'],metrics=[dict(code='TEST-01',title='测试平均天数',numerator='numerator',denominator='denominator',unit='天/人',page=1)]),candidate)
        with self.assertRaises(ValueError):normalize_mapping(self.draft,'TEST-COMPANY','TEST-CATALOG',catalog,self.source)
    def test_clinical_subset_constraints_are_not_bypassed(self):
        self.data['summary']['variables']['beds_rehab']['value']=11
        with self.assertRaises(ValueError):self.render()

    def test_malformed_dataset_cannot_silently_change_queue(self):
        for key,value in (('mode','invented'),('start','2027-02-30'),('end','2026-12-31'),('coverage_reference',''),('as_of',None)):
            data=copy.deepcopy(self.data);data[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):self.render(data=data)

if __name__=='__main__':unittest.main()
