import copy,unittest
from rehab.quality_case_rules import CLASSIFICATIONS,FACTS,TIMES,ASSESSMENTS,normalize,result,population_summary,preview_summary

def content():
    return dict(schema='rehab-quality-case-v1',classification={k:dict(state='Unknown',reference='') for k in CLASSIFICATIONS},facts={k:dict(state='Unknown',reference='') for k in FACTS},
        times={k:dict(at=None,reference='') for k in TIMES},assessments={k:dict(state='Unknown',reference='') for k in ASSESSMENTS},bindings=[],
        adl=dict(direction='Unknown',minimum_change=None,reference=''),first_intervention=dict(state='Unknown',at=None,reference=''),note='TEST clinical abstraction, hospital clock; not a treatment order')
def set_state(c,section,key,state):c[section][key]=dict(state=state,reference='TEST original chart source')
def pair():
    c=content();c['adl']=dict(direction='Higher',minimum_change=2,reference='TEST verified scale direction and minimal change')
    c['bindings']=[dict(purpose='ADL',task=n,observed_at=t,reference='TEST actual observed time') for n,t in (('a','2026-10-01 10:00:00'),('b','2026-10-02 10:00:00'))]
    return c,{'a':dict(stage='Initial',template='TEST scale',template_digest='fixed',score=0),'b':dict(stage='Final',template='TEST scale',template_digest='fixed',score=3)}

class QualityCaseTests(unittest.TestCase):
    def test_versioned_treatment_source_keeps_legacy_shape(self):
        old=normalize(content());self.assertNotIn('therapy_session',old['first_intervention'])
        new=content();new['schema']='rehab-quality-case-v2';new['first_intervention']={'state':'Recorded','at':'2026-10-03 10:00:00','reference':'TEST scope checked','therapy_session':'TEST-SOURCE'}
        self.assertEqual(normalize(new)['first_intervention']['therapy_session'],'TEST-SOURCE')
        new['first_intervention']['state']='Unknown';new['first_intervention']['at']=None
        with self.assertRaises(ValueError):normalize(new)
        new['first_intervention']['therapy_session']='';self.assertEqual(normalize(new)['first_intervention']['therapy_session'],'')
        new['schema']='rehab-quality-case-v1'
        with self.assertRaises(ValueError):normalize(new)
    def test_assessment_source_v3_is_exclusive_and_requires_recorded_time(self):
        value=content();value['schema']='rehab-quality-case-v3'
        value['first_intervention']={'state':'Recorded','at':'2026-10-03 10:00:00','reference':'TEST reviewed','therapy_session':'','assessment_task':'A'}
        self.assertEqual(normalize(value)['first_intervention']['assessment_task'],'A')
        value['first_intervention']['therapy_session']='S'
        with self.assertRaises(ValueError):normalize(value)
        value['first_intervention'].update(therapy_session='',state='Unknown',at=None)
        with self.assertRaises(ValueError):normalize(value)
        value['first_intervention']['assessment_task']=''
        self.assertEqual(normalize(value)['first_intervention']['assessment_task'],'')
    def test_unknown_is_not_no(self):self.assertIsNone(result(normalize(content()),{})['vte'])
    def test_unknown_adl_is_not_no_improvement(self):self.assertIsNone(result(normalize(content()),{})['adl_improved'])
    def test_explicit_negative_with_source(self):
        c=content();set_state(c,'facts','vte','No');self.assertIs(result(normalize(c),{})['vte'],False)
    def test_negative_without_source_rejected(self):
        c=content();c['facts']['vte']['state']='No'
        with self.assertRaises(ValueError):normalize(c)
    def test_empty_dates_not_invented(self):self.assertIsNone(normalize(content())['times']['vitals_stable']['at'])
    def test_date_only_is_not_a_clinical_time(self):
        c=content();c['times']['vitals_stable']=dict(at='2026-10-01',reference='TEST')
        with self.assertRaises(ValueError):normalize(c)
    def test_aware_and_naive_times_not_mixed(self):
        c=content();c['times']['vitals_stable']=dict(at='2026-10-01T10:00:00+08:00',reference='TEST')
        with self.assertRaises(ValueError):normalize(c)
    def test_bladder_subgroup_cannot_contradict_spinal(self):
        c=content();set_state(c,'classification','spinal','No');set_state(c,'classification','spinal_bladder','Yes')
        with self.assertRaises(ValueError):normalize(c)
    def test_true_adl_from_archived_zero_score_pair(self):
        c,s=pair();self.assertIs(result(normalize(c),s)['adl_improved'],True)
    def test_adl_lower_is_better_is_explicit(self):
        c,s=pair();c['adl']['direction']='Lower';self.assertIs(result(normalize(c),s)['adl_improved'],False)
    def test_zero_threshold_rejected(self):
        c,s=pair();c['adl']['minimum_change']=0
        with self.assertRaises(ValueError):normalize(c)
    def test_no_default_improvement_threshold(self):
        c,s=pair();c['adl']['minimum_change']=None;self.assertIsNone(result(normalize(c),s)['adl_improved'])
    def test_different_scale_version_not_compared(self):
        c,s=pair();s['b']['template_digest']='new version'
        with self.assertRaises(ValueError):result(normalize(c),s)
    def test_final_must_be_later(self):
        c,s=pair();c['bindings'][1]['observed_at']=c['bindings'][0]['observed_at']
        with self.assertRaises(ValueError):result(normalize(c),s)
    def test_missing_final_remains_unknown(self):
        c,s=pair();c['bindings']=c['bindings'][:1];self.assertIsNone(result(normalize(c),s)['adl_improved'])
    def test_multiple_ambiguous_baselines_rejected(self):
        c,s=pair();c['bindings'].append(dict(purpose='ADL',task='c',observed_at='2026-10-01 12:00:00',reference='TEST'));s['c']=dict(s['a'])
        with self.assertRaises(ValueError):result(normalize(c),s)
    def test_not_assessed_never_implies_no_adl_improvement(self):
        c=content();set_state(c,'assessments','adl','NotDone');self.assertIsNone(result(normalize(c),{})['adl_improved'])
    def test_explicit_unperformed_motor_is_negative(self):
        c=content();set_state(c,'assessments','motor','NotDone');self.assertIs(result(normalize(c),{})['eval_motor'],False)
    def test_done_requires_real_bound_assessment(self):
        c=content();set_state(c,'assessments','motor','Done')
        with self.assertRaises(ValueError):result(normalize(c),{})
    def test_asia_alone_not_complete_neurologic_assessment(self):
        c,s=pair();c['bindings']=[dict(c['bindings'][0],purpose='ASIA')];self.assertIsNone(result(normalize(c),s)['eval_spinal'])
    def test_duplicate_bindings_rejected(self):
        c,s=pair();c['bindings'].append(copy.deepcopy(c['bindings'][0]))
        with self.assertRaises(ValueError):normalize(c)
    def test_first_without_actual_time_rejected(self):
        c=content();c['first_intervention']=dict(state='Recorded',at=None,reference='TEST')
        with self.assertRaises(ValueError):normalize(c)
    def test_stroke_requires_both_stability_times(self):
        c=content();c['first_intervention']=dict(state='Recorded',at='2026-10-03 10:00:00',reference='TEST');c['times']['vitals_stable']=dict(at='2026-10-01 10:00:00',reference='TEST');self.assertIsNone(result(normalize(c),{})['early_stroke'])
    def test_stroke_clock_uses_later_of_two_stable_times(self):
        c=content();c['first_intervention']=dict(state='Recorded',at='2026-10-03 10:00:00',reference='TEST');c['times']['vitals_stable']=dict(at='2026-10-01 00:00:00',reference='TEST');c['times']['neuro_stable']=dict(at='2026-10-01 10:00:00',reference='TEST');self.assertIs(result(normalize(c),{})['early_stroke'],True)
    def test_intervention_before_stability_is_not_early_success(self):
        c=content();c['first_intervention']=dict(state='Recorded',at='2026-10-01 10:00:00',reference='TEST');c['times']['spinal_complete']=dict(at='2026-10-01 11:00:00',reference='TEST');self.assertIs(result(normalize(c),{})['early_spinal'],False)
    def test_joint_24_hour_boundary(self):
        c=content();c['first_intervention']=dict(state='Recorded',at='2026-10-02 10:00:01',reference='TEST');c['times']['replacement_surgery']=dict(at='2026-10-01 10:00:00',reference='TEST');self.assertIs(result(normalize(c),{})['early_replacement'],False)
    def test_patient_deduplicated_across_readmissions(self):
        s=population_summary([dict(patient='p',values=dict(rehab=True,stroke=True,adl_improved=True)),dict(patient='p',values=dict(rehab=True,stroke=True,adl_improved=None))]);self.assertEqual(s['variables']['inpatients']['value'],1);self.assertEqual(s['variables']['adl_all']['value'],1)
    def test_denominator_keeps_unassessed_patients(self):
        s=population_summary([dict(patient='p',values=dict(rehab=True,adl_improved=True)),dict(patient='q',values=dict(rehab=True,adl_improved=None))]);self.assertEqual(s['variables']['inpatients']['value'],2);self.assertIsNone(s['variables']['adl_all']['value']);self.assertEqual(s['variables']['adl_all']['confirmed'],1);self.assertEqual(s['variables']['adl_all']['unknown'],1)
    def test_negative_cohort_member_excludes_unknown_outcome(self):
        s=population_summary([dict(patient='p',values=dict(rehab=False,adl_improved=None))]);self.assertEqual(s['variables']['adl_all']['value'],0)
    def test_missing_case_affects_all_eligible_counts(self):self.assertIsNone(population_summary([dict(patient='p')])['variables']['inpatients']['value'])
    def test_resources_not_guessed_from_case_counts(self):self.assertIsNone(population_summary([])['variables']['beds_rehab']['value'])
    def test_empty_population_has_real_zero_patient_operands(self):self.assertEqual(population_summary([])['variables']['stroke_hospital']['value'],0)
    def test_user_visible_counts_cannot_be_promoted_to_whole_hospital(self):
        v=preview_summary([dict(patient='p',values=dict(stroke=True,early_stroke=True))])['variables'];self.assertIsNone(v['stroke_hospital']['value']);self.assertEqual(v['stroke_hospital']['confirmed'],1);self.assertTrue(v['early_stroke']['scope_unknown'])

if __name__=='__main__':unittest.main()
