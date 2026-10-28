import copy,json,unittest
from rehab.assessment_rules import build_snapshot,digest
from rehab.quality_scale_rules import normalize,snapshot,check_binding
from rehab.quality_case_rules import normalize as case_normalize
from tests.test_quality_case_rules import content


def definition(adl=False):
    c=dict(schema='rehab-quality-scale-v1',version='TEST-1',template='TEST-T',valid_from='2026-10-01',valid_to='2026-10-31',basis='TEST clinically reviewed scale',purposes=[dict(purpose='ADL' if adl else 'Motor',reference='TEST source')],adl=dict(direction='Higher',minimum_change=2,reference='TEST sourced criterion') if adl else dict(direction='Unknown',minimum_change=None,reference=''))
    return c


def frozen(adl=False):
    c=definition(adl);scale=build_snapshot(dict(name='TEST-T',scale_min=0,scale_max=4,parameters=[dict(assessment_parameter='TEST-P')],assessment_description='TEST scale'))
    c.update(template_snapshot=scale,template_digest=digest(scale));return normalize(c)


def source(adl=False):
    c=frozen(adl);return snapshot(dict(name='M',company='C',version=c['version'],template=c['template'],valid_from=c['valid_from'],valid_to=c['valid_to'],status='Approved',definition_json=json.dumps(c),definition_digest=digest(c),reviewed_by='other',reviewed_at='2026-10-01 00:00:00'))


class QualityScaleRulesTests(unittest.TestCase):
    def test_frozen_definition_is_stable_and_reproducible(self):
        c=frozen();self.assertEqual(normalize(c),c);self.assertEqual(c['template_digest'],digest(c['template_snapshot']))
    def test_missing_purpose_duplicate_and_unknown_keys_rejected(self):
        for change in ('empty','duplicate','extra','unknown'):
            c=definition()
            if change=='empty':c['purposes']=[]
            elif change=='duplicate':c['purposes']*=2
            elif change=='extra':c['extra']='bad'
            else:c['purposes'][0]['purpose']='automatic-diagnosis'
            with self.assertRaises(ValueError):normalize(c)
    def test_adl_requires_explicit_supported_criterion(self):
        for change in ({'direction':'Unknown'},{'minimum_change':0},{'minimum_change':True},{'reference':''}):
            c=definition(True);c['adl'].update(change)
            with self.assertRaises(ValueError):normalize(c)
    def test_non_adl_has_no_unrelated_change_rule(self):
        c=definition();c['adl']=definition(True)['adl']
        with self.assertRaises(ValueError):normalize(c)
    def test_changed_template_cannot_keep_original_digest(self):
        c=frozen();c['template_snapshot']['parameters'][0]['maximum_score']=5
        with self.assertRaises(ValueError):normalize(c)
    def test_only_approved_consistent_metadata_may_bind(self):
        c=frozen();doc=dict(name='M',company='C',version=c['version'],template=c['template'],valid_from=c['valid_from'],valid_to=c['valid_to'],status='Approved',definition_json=json.dumps(c),definition_digest=digest(c))
        for change in ({'status':'Pending Review'},{'status':'Withdrawn'},{'version':'other'},{'template':'other'},{'definition_digest':'changed'}):
            with self.assertRaises(ValueError):snapshot({**doc,**change})
    def test_exact_version_purpose_company_and_actual_date(self):
        s=source();a=dict(company='C',template='TEST-T',template_digest=s['definition']['template_digest'],assessed_at='2026-10-02 10:00:00');check_binding(s,a,'Motor')
        for change in ({'company':'OTHER'},{'template':'OTHER'},{'template_digest':'new version'},{'assessed_at':None},{'assessed_at':'2026-11-01 00:00:00'}):
            with self.assertRaises(ValueError):check_binding(s,{**a,**change},'Motor')
        with self.assertRaises(ValueError):check_binding(s,a,'ADL')
    def test_adl_rule_is_fixed_by_approved_mapping(self):
        s=source(True);a=dict(company='C',template='TEST-T',template_digest=s['definition']['template_digest'],assessed_at='2026-10-02 10:00:00');check_binding(s,a,'ADL',s['definition']['adl'])
        with self.assertRaises(ValueError):check_binding(s,a,'ADL',{**s['definition']['adl'],'minimum_change':1})
    def test_case_v5_explicit_per_binding_map_preserves_v4(self):
        c=content();c.update(schema='rehab-quality-case-v5',diagnosis_map='');c['first_intervention'].update(therapy_session='',assessment_task='');c['bindings']=[dict(purpose='Motor',task='A',observed_at='2026-10-02 10:00:00',reference='TEST source',scale_map='M')]
        self.assertEqual(case_normalize(c)['bindings'][0]['scale_map'],'M');c['schema']='rehab-quality-case-v4'
        with self.assertRaises(ValueError):case_normalize(c)
        c['bindings'][0].pop('scale_map');self.assertNotIn('scale_map',case_normalize(c)['bindings'][0])

if __name__=='__main__':unittest.main()
