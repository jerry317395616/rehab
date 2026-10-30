import copy
import csv
import hashlib
import io
import json
import unittest
import zipfile
from rehab.assessment_rules import digest
from rehab.quality_review_pack import build,selected_names,NOTICE_URL
from rehab.quality_rules import calculate,frozen_definition,normalize

class ReviewPackTests(unittest.TestCase):
    def setUp(self):
        definition=json.loads(json.dumps(frozen_definition()))
        content=normalize(dict(schema='rehab-quality-v1',title='TEST report',start='2026-01-01',end='2026-01-31',scope='=TEST potentially dangerous',basis='TEST same cohort',catalog_version=definition['version'],source_note='TEST source',variables={k:dict(value=0,reference='TEST '+k) for k in definition['variables']}),definition)
        content['variables']['beds_hospital']['value']=100
        self.report=dict(name='TEST-R1',company='TEST-HOSPITAL',department='',period_start=content['start'],period_end=content['end'],catalog_version=definition['version'],catalog=None,source_dataset=None,operand_mapping=None,content_digest=digest(content),definition_digest=digest(definition),mapping_digest=None,created_by='TEST author',reviewed_by='TEST reviewer',reviewed_at='2026-02-01',status='Approved',content=content,definition=definition,metrics=calculate(content,definition))
    def package(self,reports=None):return build('TEST-HOSPITAL',reports if reports is not None else [self.report],'TEST USER','2026-02-02 10:00:00','TEST review')
    def test_archive_has_verifiable_exact_snapshots_and_no_scoring(self):
        data,manifest=self.package()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(set(z.namelist()),{'manifest.json','metrics.csv','report-snapshots.json'})
            self.assertEqual(manifest,json.loads(z.read('manifest.json')))
            for name,expected in manifest['files'].items():self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(),expected)
            snapshots=json.loads(z.read('report-snapshots.json'))
            self.assertEqual(snapshots['reports'][0],self.report)
            self.assertEqual(manifest['national_reference']['url'],NOTICE_URL)
            self.assertIn('不计算评级',manifest['limitation'])
            self.assertEqual(manifest['metric_rows'],len(self.report['metrics']))
    def test_csv_retains_zero_and_no_base_and_escapes_untrusted_formulas(self):
        data,_=self.package()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            rows=list(csv.DictReader(io.StringIO(z.read('metrics.csv').decode('utf-8-sig'))))
        self.assertTrue(all(row['统计范围']=="'=TEST potentially dangerous" for row in rows))
        row=next(x for x in rows if x['分母']=='100')
        self.assertEqual(row['分子'],'0');self.assertEqual(row['结果'],'0.0000')
        no_base=next(x for x in rows if x['状态']=='NoBase')
        self.assertEqual(no_base['分母'],'0');self.assertEqual(no_base['结果'],'')
    def test_each_period_stays_separate(self):
        second=copy.deepcopy(self.report);second['name']='TEST-R2';second['period_start']='2026-02-01';second['period_end']='2026-02-28';second['content']['start']=second['period_start'];second['content']['end']=second['period_end'];second['content_digest']=digest(second['content'])
        archive,manifest=self.package([second,self.report])
        with zipfile.ZipFile(io.BytesIO(archive)) as z:rows=list(csv.DictReader(io.StringIO(z.read('metrics.csv').decode('utf-8-sig'))))
        self.assertEqual(manifest['report_count'],2)
        self.assertEqual(len(rows),2*len(self.report['metrics']))
        self.assertEqual({r['报表编号'] for r in rows},{'TEST-R1','TEST-R2'})
        self.assertEqual({r['开始日期'] for r in rows},{'2026-01-01','2026-02-01'})
    def test_tampering_and_draft_are_rejected(self):
        for change in ('status','company','content','definition','metrics','period','version','digest','reviewer'):
            report=copy.deepcopy(self.report)
            if change=='status':report['status']='Draft'
            if change=='company':report['company']='OTHER'
            if change=='content':report['content']['scope']='changed'
            if change=='definition':report['definition']['version']='changed'
            if change=='metrics':report['metrics'][0]['result']='99.0000'
            if change=='period':report['period_start']='2026-02-01'
            if change=='version':report['catalog_version']='changed'
            if change=='digest':report['definition_digest']='0'*64
            if change=='reviewer':report['reviewed_by']=''
            with self.subTest(change=change),self.assertRaises(ValueError):self.package([report])
    def test_missing_is_never_treated_as_zero(self):
        report=copy.deepcopy(self.report);report['content']['variables']['beds_rehab']={'value':None,'reference':''};report['content_digest']=digest(report['content']);report['metrics']=calculate(report['content'],report['definition'])
        with self.assertRaises(ValueError):self.package([report])
    def test_names_are_bounded_and_unique(self):
        for names in ([],['x','x'],['x']*21,[''],[' x'],[None]):
            with self.subTest(names=names),self.assertRaises(ValueError):selected_names(names)
        self.assertEqual(selected_names('["b","a"]'),['a','b'])
    def test_zip_is_deterministic_for_identical_inputs(self):self.assertEqual(self.package()[0],self.package()[0])

    def test_inventory_preserves_linked_and_unlinked_without_claiming_compliance(self):
        criteria=dict(standard_title='TEST standard',standard_version='2026',standard_reference='TEST hospital source',criteria=[
            dict(code='A1',title='=TEST criterion',reference='page 1',report_names=['TEST-R1'],note='TEST evidence'),
            dict(code='A2',title='TEST other',reference='page 2',report_names=[],note='')])
        archive,manifest=build('TEST-HOSPITAL',[self.report],'TEST USER','2026-02-02','TEST purpose',json.dumps(criteria))
        self.assertEqual((manifest['criteria_inventory']['total'],manifest['criteria_inventory']['linked'],manifest['criteria_inventory']['unlinked']),(2,1,1))
        self.assertIn('不证明',manifest['criteria_inventory']['note'])
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            for name,expected in manifest['files'].items():self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(),expected)
            self.assertEqual(json.loads(z.read('criteria.json')),criteria)
            rows=list(csv.DictReader(io.StringIO(z.read('criteria.csv').decode('utf-8-sig'))))
        self.assertEqual(rows[0]['条款名称'],"'=TEST criterion")
        self.assertEqual(rows[0]['关联状态'],'已关联报表，仍需核验')
        self.assertEqual(rows[1]['关联状态'],'未关联报表')

    def test_inventory_cannot_reference_unselected_duplicate_or_invalid_reports(self):
        base=dict(standard_title='TEST standard',standard_version='2026',standard_reference='TEST source',criteria=[dict(code='A1',title='A',reference='page 1',report_names=['TEST-R1'],note='')])
        variants=[]
        for names in (['NOT-SELECTED'],['TEST-R1','TEST-R1'],[None]):
            v=copy.deepcopy(base);v['criteria'][0]['report_names']=names;variants.append(v)
        v=copy.deepcopy(base);v['criteria'].append(dict(v['criteria'][0],code='a1'));variants.append(v)
        v=copy.deepcopy(base);v['criteria'][0]['reference']='';variants.append(v)
        v=copy.deepcopy(base);v['criteria'][0]['note']='\x00';variants.append(v)
        v=copy.deepcopy(base);v['criteria']=[];variants.append(v)
        v=copy.deepcopy(base);v['standard_reference']='';variants.append(v)
        for value in variants:
            with self.subTest(value=value),self.assertRaises(ValueError):build('TEST-HOSPITAL',[self.report],'TEST USER','2026-02-02','TEST purpose',value)

    def test_independently_reviewed_inventory_provenance_in_manifest(self):
        criteria=dict(standard_title='TEST standard',standard_version='2026',standard_reference='TEST source',criteria=[dict(code='A1',title='A',reference='page 1',report_names=['TEST-R1'],note='')])
        review=dict(name='TEST inventory',content_digest='a'*64,created_by='TEST author',reviewed_by='TEST reviewer',reviewed_at='2026-02-01',note='TEST review only')
        archive,manifest=build('TEST-HOSPITAL',[self.report],'TEST USER','2026-02-02','TEST purpose',criteria,review)
        self.assertEqual(manifest['criteria_inventory']['independent_review'],review)
        with zipfile.ZipFile(io.BytesIO(archive)) as z:self.assertEqual(json.loads(z.read('manifest.json'))['criteria_inventory']['independent_review'],review)
        review['reviewed_by']=review['created_by']
        with self.assertRaises(ValueError):build('TEST-HOSPITAL',[self.report],'TEST USER','2026-02-02','TEST purpose',criteria,review)

if __name__=='__main__':unittest.main()
