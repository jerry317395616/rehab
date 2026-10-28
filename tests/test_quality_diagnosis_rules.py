import copy,json,unittest
from rehab.assessment_rules import digest
from rehab.quality_diagnosis_rules import normalize,matches,snapshot
from rehab.quality_case_rules import normalize as case_normalize
from tests.test_quality_case_rules import content


def definition():
    return dict(schema='rehab-quality-diagnosis-v1',version='TEST-1',valid_from='2026-10-01',valid_to='2026-10-31',basis='TEST explicit hospital mapping',rows=[dict(diagnosis='TEST-DX',group='stroke',reference='TEST clinical review source')])


def mapping():
    c=normalize(definition());c['rows'][0]['diagnosis_text']='TEST Diagnosis'
    return dict(name='M',company='C',definition_json=json.dumps(c),definition_digest=digest(c),status='Approved',reviewed_by='other',reviewed_at='2026-10-01 00:00:00')


class DiagnosisMappingTests(unittest.TestCase):
    def test_closed_positive_exact_match_and_no_fuzzy_guess(self):
        c=normalize(definition());self.assertEqual(len(matches(c,['TEST-DX'])),1)
        for names in ([],['TEST-DX-other'],['test-dx']):self.assertEqual(matches(c,names),[])
    def test_normalized_rows_are_stable_and_source_labels_preserved(self):
        value=definition();value['rows'][0]['diagnosis_text']='TEST Diagnosis';c=normalize(value);self.assertEqual(normalize(c),c);self.assertEqual(c['rows'][0]['diagnosis_text'],'TEST Diagnosis')
    def test_not_allowed_to_infer_rehab_department_from_diagnosis(self):
        value=definition();value['rows'][0]['group']='rehab'
        with self.assertRaises(ValueError):normalize(value)
    def test_dates_basis_and_pair_uniqueness(self):
        for change in ('duplicate','period','basis','unknown_field'):
            value=definition()
            if change=='duplicate':value['rows'].append(copy.deepcopy(value['rows'][0]))
            elif change=='period':value['valid_to']='2026-09-30'
            elif change=='basis':value['rows'][0]['reference']=''
            else:value['extra']='not allowed'
            with self.assertRaises(ValueError):normalize(value)
    def test_bladder_requires_explicit_spinal_mapping(self):
        c=definition();c['rows'][0]['group']='spinal_bladder'
        with self.assertRaises(ValueError):normalize(c)
        c['rows'].append(dict(c['rows'][0],group='spinal'));self.assertEqual(len(normalize(c)['rows']),2)
    def test_snapshot_is_company_date_approval_and_digest_scoped(self):
        episode=dict(company='C',admitted_at='2026-10-01 00:00:00',diagnoses=['TEST-DX']);doc=mapping();value=snapshot(doc,episode)
        self.assertEqual(value['matches'][0]['group'],'stroke')
        for change in ({'status':'Pending Review'},{'status':'Withdrawn'},{'company':'OTHER'},{'definition_digest':'changed'}):
            with self.assertRaises(ValueError):snapshot({**doc,**change},episode)
        for change in ({'admitted_at':'2026-11-01 00:00:00'},{'diagnoses':[]}):
            with self.assertRaises(ValueError):snapshot(doc,{**episode,**change})
    def test_new_case_schema_keeps_old_shapes_and_requires_explicit_reference(self):
        old=case_normalize(content());self.assertNotIn('diagnosis_map',old)
        c=content();c['schema']='rehab-quality-case-v4';c['diagnosis_map']='M';c['first_intervention'].update(therapy_session='',assessment_task='')
        self.assertEqual(case_normalize(c)['diagnosis_map'],'M');c['schema']='rehab-quality-case-v3'
        with self.assertRaises(ValueError):case_normalize(c)

if __name__=='__main__':unittest.main()
