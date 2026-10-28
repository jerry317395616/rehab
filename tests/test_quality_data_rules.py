import copy,unittest
from rehab.quality_data_rules import RESOURCES,resource_content,period,new_data,ready,report_content,snapshot_digest,missing_operand_rows
from rehab.quality_rules import normalize,calculate

def resource(known=False):
    return dict(schema='rehab-quality-resources-v1',start='2026-10-01',end='2026-10-25',basis='TEST open bed stock and registered rehab workforce',source_note='TEST original dated hospital resource sheet',variables={k:dict(value=0 if known else None,reference='TEST original source' if known else '') for k in RESOURCES})
def dataset(rows=None,res=None,department=None,coverage='TEST actual whole-hospital reconciliation'):
    return new_data('TEST Company','2026-10-01','2026-10-25','Admissions',department,'2026-10-25 12:00:00',rows or [],res,coverage,True)

class QualityDataTests(unittest.TestCase):
    def test_unknown_resources_not_zero(self):self.assertTrue(all(r['value'] is None for r in resource_content(resource())['variables'].values()))
    def test_zero_is_a_real_sourced_value(self):self.assertEqual(resource_content(resource(True))['variables']['physicians']['value'],0)
    def test_zero_without_source_rejected(self):
        c=resource(True);c['variables']['physicians']['reference']=''
        with self.assertRaises(ValueError):resource_content(c)
    def test_all_five_resource_operands_required(self):
        c=resource();c['variables'].pop('physicians')
        with self.assertRaises(ValueError):resource_content(c)
    def test_no_boolean_or_decimal_counts(self):
        for n in (True,1.5,-1,'3'):
            c=resource(True);c['variables']['nurses']['value']=n
            with self.assertRaises(ValueError):resource_content(c)
    def test_rehab_beds_subset_hospital(self):
        c=resource(True);c['variables']['beds_rehab']['value']=1
        with self.assertRaises(ValueError):resource_content(c)
    def test_leap_year_366_days_allowed(self):self.assertEqual(period('2024-01-01','2024-12-31')[2],'2025-01-01')
    def test_367_inclusive_days_rejected(self):
        with self.assertRaises(ValueError):period('2024-01-01','2025-01-01')
    def test_period_max_overflow_rejected(self):
        with self.assertRaises(ValueError):period('9999-12-31','9999-12-31')
    def test_resources_do_not_invent_patient_operands(self):
        d=dataset([dict(patient='p',values={})],resource_content(resource(True)));self.assertIsNone(d['summary']['variables']['inpatients']['value']);self.assertIn('inpatients',d['summary']['missing'])
    def test_empty_cohort_zero_is_valid_with_complete_real_scope(self):self.assertTrue(ready(dataset(res=resource_content(resource(True)))))
    def test_department_count_cannot_be_whole_hospital_report(self):self.assertFalse(ready(dataset(res=resource_content(resource(True)),department='TEST one ward')))
    def test_without_full_authorization_not_report_ready(self):
        d=dataset(res=resource_content(resource(True)));d['complete_scope']=False;self.assertFalse(ready(d))
    def test_without_reconciliation_reference_not_ready(self):self.assertFalse(ready(dataset(res=resource_content(resource(True)),coverage='')))
    def test_missing_source_cannot_become_report_ready(self):self.assertFalse(ready(dataset()))
    def test_snapshot_digest_binds_rows_and_refs(self):
        d=dataset();refs=dict(admissions=[],cases=[]);a=snapshot_digest(d,refs);d['coverage_reference']='changed';self.assertNotEqual(a,snapshot_digest(d,refs))
    def test_report_is_reproducible_and_all_22_defined(self):
        d=dataset(res=resource_content(resource(True)));c=normalize(report_content(d,'TEST_frozen','abc'));self.assertEqual(len(calculate(c)),22);self.assertTrue(all(x['state']=='NoBase' for x in calculate(c)))
    def test_report_identity_does_not_change_for_new_snapshot_name(self):
        d=dataset(res=resource_content(resource(True)));a=report_content(d,'v1','a');b=report_content(d,'v2','b');self.assertEqual((a['scope'],a['basis']),(b['scope'],b['basis']));self.assertNotEqual(a['variables']['ivg']['reference'],b['variables']['ivg']['reference'])
    def test_modes_have_distinct_explicit_basis(self):
        d=dataset(res=resource_content(resource(True)));a=report_content(d,'n','a');d['mode']='Discharges';self.assertNotEqual(a['basis'],report_content(d,'n','a')['basis'])
    def test_frozen_definition_is_part_of_report(self):
        d=dataset(res=resource_content(resource(True)));self.assertEqual(report_content(d,'n','a')['catalog_version'],d['definition']['version'])

class MissingOperandTests(unittest.TestCase):
    def row(self,patient,admission,values,case='TEST case',stale=False):
        return dict(patient=patient,admission=admission,admission_snapshot=dict(patient_name='TEST patient',department='TEST ward'),values=values,case_snapshot=dict(name=case) if case else None,source_stale=stale)
    def test_unknown_is_counted_once_per_patient_and_explains_input(self):
        rows=[self.row('p','a',dict(rehab=True,stroke=True,adl_improved=None)),self.row('p','b',dict(rehab=True,stroke=None,adl_improved=None))]
        result=missing_operand_rows(rows,'adl_stroke')
        self.assertEqual((result['patient_count'],result['episode_count']),(1,2))
        self.assertEqual(result['rows'][0]['missing'],['ADL 改善结果及初末期依据'])
        self.assertIn('脑卒中',result['rows'][1]['missing'])
    def test_positive_any_episode_resolves_patient_regardless_of_order(self):
        a=self.row('p','a',dict(rehab=True,stroke=True,adl_improved=None));b=self.row('p','b',dict(rehab=True,stroke=True,adl_improved=True))
        for rows in ([a,b],[b,a]):self.assertEqual(missing_operand_rows(rows,'adl_stroke')['patient_count'],0)
    def test_unknown_wins_over_negative_if_no_positive_regardless_of_order(self):
        a=self.row('p','a',dict(rehab=False,stroke=True,adl_improved=None));b=self.row('p','b',dict(rehab=True,stroke=True,adl_improved=None))
        for rows in ([a,b],[b,a]):
            x=missing_operand_rows(rows,'adl_stroke');self.assertEqual((x['patient_count'],x['episode_count']),(1,1));self.assertEqual(x['rows'][0]['admission'],'b')
    def test_negative_episode_never_adds_spurious_missing(self):
        row=self.row('p','a',dict(rehab=False,adl_improved=None));self.assertEqual(missing_operand_rows([row],'adl_all')['episode_count'],0)
    def test_absent_and_stale_case_are_not_claimed_as_current(self):
        rows=[self.row('p','a',{},case=''),self.row('q','b',{},stale=True)]
        result=missing_operand_rows(rows,'inpatients');self.assertEqual(result['rows'][0]['case'],'');self.assertTrue(result['rows'][1]['source_stale'])
    def test_pages_preserve_all_matching_episodes_and_summary(self):
        rows=[self.row('p'+str(i),'a'+str(i),{}) for i in range(31)]
        a=missing_operand_rows(rows,'inpatients');b=missing_operand_rows(rows,'inpatients',2)
        self.assertEqual((a['patient_count'],a['episode_count'],len(a['rows'])),(31,31,30));self.assertTrue(a['has_more']);self.assertEqual(len(b['rows']),1);self.assertFalse(b['has_more'])
    def test_every_operand_matches_existing_patient_summary(self):
        from rehab.quality_case_rules import population_summary,OPERAND_SPECS
        rows=[self.row('p','a',dict(rehab=True,stroke=True,adl_improved=None)),self.row('p','b',dict(rehab=False)),self.row('q','c',{}),self.row('r','d',dict(rehab=True,stroke=True,adl_improved=True))]
        summary=population_summary(rows)['variables']
        for operand in OPERAND_SPECS:self.assertEqual(missing_operand_rows(rows,operand)['patient_count'],summary[operand]['unknown'],operand)
    def test_resource_and_invalid_pages_rejected(self):
        for metric,page in [('beds_rehab',1),('nonexistent',1),('inpatients',0),('inpatients',True)]:
            with self.assertRaises(ValueError):missing_operand_rows([],metric,page)

if __name__=='__main__':unittest.main()
