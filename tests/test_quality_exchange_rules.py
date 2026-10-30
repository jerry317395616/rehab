import copy,csv,io,json,unittest
from rehab.assessment_rules import digest
from rehab.quality_exchange_rules import SCHEMA,normalize,validate,render,normalize_batch,normalize_packages
import tests.test_quality_review_pack as fixtures

class QualityExchangeTests(unittest.TestCase):
    def setUp(self):
        fixture=fixtures.ReviewPackTests();fixture.setUp();self.report=fixture.report;self.definition=self.report['definition'];self.metrics=self.report['metrics'];self.code=self.metrics[0]['code']
        self.draft=dict(schema=SCHEMA,title='TEST layout',destination='TEST regulator',spec_reference='TEST hospital-authorized format',valid_from='2026-01-01',valid_to='2026-12-31',scope_note='TEST only the explicitly selected metric',columns=[dict(header='指标',source='indicator_code',required=True,constant=''),dict(header='分子',source='numerator',required=True,constant=''),dict(header='分母',source='denominator',required=True,constant=''),dict(header='值',source='result',required=True,constant='')],metric_map={self.code:'TEST-EXTERNAL-001'})
    def profile(self):return normalize(self.draft,'TEST-HOSPITAL','TEST-R1',self.definition)
    def render(self,profile=None,report=None):return render(profile or self.profile(),'TEST-HOSPITAL','TEST-R1',self.definition,report or self.report)
    def test_explicit_format_preserves_order_zero_and_identifies_omissions(self):
        raw,manifest=self.render();rows=list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))
        self.assertEqual(rows[0],['指标','分子','分母','值']);self.assertEqual(rows[1],['TEST-EXTERNAL-001','0','100','0.0000'])
        self.assertEqual(manifest['mapped'],1);self.assertEqual(len(manifest['omitted']),len(self.metrics)-1);self.assertNotIn(self.code,manifest['omitted'])
    def test_exact_definition_and_snapshot_are_bound(self):
        original=self.profile()
        for key in ('definition_digest','company','reference_report'):
            value=copy.deepcopy(original);value[key]='changed'
            with self.subTest(key=key),self.assertRaises(ValueError):validate(value,'TEST-HOSPITAL','TEST-R1',self.definition)
        other=copy.deepcopy(self.definition);other['metrics'][0]['title']='different'
        with self.assertRaises(ValueError):validate(original,'TEST-HOSPITAL','TEST-R1',other)
    def test_no_implicit_or_duplicate_targets(self):
        for change in ('empty','unknown','duplicate','headers','missing_code','required_string','constant_smuggled'):
            draft=copy.deepcopy(self.draft)
            if change=='empty':draft['metric_map']={}
            if change=='unknown':draft['metric_map']={'UNKNOWN':'TARGET'}
            if change=='duplicate':draft['metric_map'][self.metrics[1]['code']]='test-external-001'
            if change=='headers':draft['columns'][1]['header']=draft['columns'][0]['header']
            if change=='missing_code':draft['columns']=draft['columns'][1:]
            if change=='required_string':draft['columns'][0]['required']='false'
            if change=='constant_smuggled':draft['columns'][0]['constant']='hidden'
            with self.subTest(change=change),self.assertRaises(ValueError):normalize(draft,'TEST-HOSPITAL','TEST-R1',self.definition)
    def test_no_base_is_never_invented_as_zero(self):
        code=next(m['code'] for m in self.metrics if m['state']=='NoBase');draft=copy.deepcopy(self.draft);draft['metric_map']={code:'TEST-ZERO-BASE'}
        with self.assertRaises(ValueError):self.render(normalize(draft,'TEST-HOSPITAL','TEST-R1',self.definition))
        draft['columns'][-1]['required']=False
        raw,_=self.render(normalize(draft,'TEST-HOSPITAL','TEST-R1',self.definition));row=list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))[1]
        self.assertEqual(row[2],'0');self.assertEqual(row[3],'')
        draft['columns']=[draft['columns'][0],draft['columns'][-1]]
        with self.assertRaises(ValueError):self.render(normalize(draft,'TEST-HOSPITAL','TEST-R1',self.definition))
    def test_untrusted_formula_is_rejected_without_altering_value(self):
        draft=copy.deepcopy(self.draft);draft['columns'].append(dict(header='来源',source='numerator_reference',required=True,constant=''))
        report=copy.deepcopy(self.report);metric=report['metrics'][0];report['content']['variables'][metric['numerator']]['reference']='=HYPERLINK("https://example.invalid")';report['content_digest']=digest(report['content'])
        with self.assertRaises(ValueError):self.render(normalize(draft,'TEST-HOSPITAL','TEST-R1',self.definition),report)
    def test_period_status_and_result_tampering_fail(self):
        for change in ('period','status','company','result','digest'):
            report=copy.deepcopy(self.report)
            if change=='period':report['content']['start']='2027-01-01';report['content']['end']='2027-01-31';report['period_start']='2027-01-01';report['period_end']='2027-01-31';report['content_digest']=digest(report['content'])
            if change=='status':report['status']='Withdrawn'
            if change=='company':report['company']='OTHER'
            if change=='result':report['metrics'][0]['result']='100.0000'
            if change=='digest':report['definition_digest']='0'*64
            with self.subTest(change=change),self.assertRaises(ValueError):self.render(report=report)
    def test_user_spec_can_be_json_without_code_execution(self):
        self.assertEqual(normalize(json.dumps(self.draft),'TEST-HOSPITAL','TEST-R1',self.definition),self.profile())
    def test_evidence_explanation_allows_multiline_but_rejects_control_characters(self):
        draft=copy.deepcopy(self.draft);draft['spec_reference']='第一行\n第二行';draft['scope_note']='范围一\n范围二'
        value=normalize(draft,'TEST-HOSPITAL','TEST-R1',self.definition);self.assertEqual(value['spec_reference'],'第一行\n第二行')
        draft['scope_note']='范围\x01无效'
        with self.assertRaises(ValueError):normalize(draft,'TEST-HOSPITAL','TEST-R1',self.definition)

    def test_batch_inputs_are_bounded_closed_and_sorted(self):
        row=lambda report,request:dict(report=report,expected_preview_digest='a'*64,request_id=request)
        value=[row('B','request_1'),row('A','request_2')]
        self.assertEqual([x['report'] for x in normalize_batch(json.dumps(value))],['A','B'])
        for bad in ([],[row(str(i),'request_'+str(i)) for i in range(11)],[row('A','request_1'),row('A','request_2')],
                    [row('A','request_1'),row('B','request_1')],[row('A','request_1')|{'extra':1}],
                    [row('A\nB','request_1')],[row('A','short')],[row('A','request_1')|{'expected_preview_digest':'A'*64}]):
            with self.subTest(bad=bad),self.assertRaises(ValueError):normalize_batch(bad)
        self.assertEqual(normalize_packages('["B","A"]'),['A','B'])
        for bad in ([],['A','A'],['B\nC'],[str(i) for i in range(11)]):
            with self.subTest(bad=bad),self.assertRaises(ValueError):normalize_packages(bad)

if __name__=='__main__':unittest.main()
