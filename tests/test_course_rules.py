import unittest
from rehab.course_rules import default_nodes,normalize_nodes,normalize_observations,evaluation_digest


class CourseRulesTests(unittest.TestCase):
    def nodes(self,n=8):return default_nodes(n,'doctor@example.invalid')
    def test_short_and_long_courses_keep_initial_and_final(self):
        for count in (1,2,3,8,10000):
            value=normalize_nodes(self.nodes(count),count)
            self.assertEqual(value[0]['session_number'],1);self.assertEqual(value[-1]['session_number'],count)
            self.assertEqual(value[-1]['stage'],'Final')
    def test_missing_duplicate_or_wrong_stage_is_rejected(self):
        for value in (self.nodes()[1:],self.nodes()+self.nodes()[:1],[{**self.nodes()[0],'session_number':2},*self.nodes()[1:]]):
            with self.subTest(value=value),self.assertRaises(ValueError):normalize_nodes(value,8)
    def test_nodes_use_closed_roles_fields_and_vitals(self):
        for change in ({'assigned_role':'Administrator'},{'arbitrary_sql':'select 1'},{'required_vitals':['pulse','pulse']},{'required_vitals':['custom']},{'require_pain':'1'}):
            with self.subTest(change=change),self.assertRaises(ValueError):normalize_nodes([{**self.nodes()[0],**change},*self.nodes()[1:]],8)
    def test_zero_is_explicit_and_unanswered_does_not_become_zero(self):
        node={'require_pain':1,'required_vitals':['pulse']}
        value=normalize_observations({'vitals':{'pulse':0},'pain':{'method':'NRS','score':0}},node,True)
        self.assertEqual(value['vitals']['pulse'],'0');self.assertEqual(value['pain']['score'],0)
        for value in ({'pain':{'method':'NRS','score':0}},{'vitals':{'pulse':1}},{'vitals':{'pulse':1},'pain':{'method':'NRS'}}):
            with self.subTest(value=value),self.assertRaises(ValueError):normalize_observations(value,node,True)
    def test_alternative_and_unable_need_explanation_without_fake_nrs(self):
        node={'require_pain':1}
        for method in ('Other','Unable'):
            with self.assertRaises(ValueError):normalize_observations({'pain':{'method':method}},node,True)
            value=normalize_observations({'pain':{'method':method,'description':'Explicit test explanation'}},node,True)
            self.assertIsNone(value['pain']['score'])
            with self.assertRaises(ValueError):normalize_observations({'pain':{'method':method,'description':'test','score':0}},node,True)
    def test_invalid_measurements_and_nrs_are_rejected(self):
        for value in ({'vitals':{'pulse':-1}},{'vitals':{'temperature':'NaN'}},{'vitals':{'spo2':101}},{'pain':{'method':'NRS','score':11}},{'pain':{'method':'NRS','score':True}},{'pain':{'method':'NRS','score':'0.5'}}):
            with self.subTest(value=value),self.assertRaises(ValueError):normalize_observations(value,{})
    def test_draft_can_remain_unanswered(self):
        value=normalize_observations({}, {'require_pain':1,'required_vitals':['pulse']})
        self.assertIsNone(value['pain']);self.assertIsNone(value['vitals']['pulse'])
    def test_digest_binds_measurements_and_assessment_source(self):
        row={'care_course':'course','node_key':'m001','observations_json':'{}','assessment_snapshot':'{}'}
        for key in ('care_course','node_key','observations_json','assessment_snapshot','observed_at','clinical_summary'):
            self.assertNotEqual(evaluation_digest(row),evaluation_digest({**row,key:'changed'}))
    def test_clinical_record_legacy_digest_and_new_course_binding(self):
        from rehab.assessment_rules import digest
        from rehab.care_rules import record_digest
        row={'treatment_task':'task','patient':'patient','actual_start':'2026-10-24 09:00:00'}
        keys=('treatment_task','nursing_task','patient','company','therapy_type','kind','template','template_digest','schema_snapshot','answers_json','point_snapshots','outcome','adverse_event','adverse_notes','actual_start','actual_end','recorded_by')
        old={key:row.get(key) for key in keys};old['actual_start']=str(old['actual_start'] or '');old['actual_end']=str(old['actual_end'] or '');old['nursing_task']=old['nursing_task'] or None
        self.assertEqual(record_digest(row),digest(old))
        new={**row,'record_schema':'clinical-record-v2','care_course':'course','course_session_index':1}
        self.assertNotEqual(record_digest(new),record_digest({**new,'course_session_index':2}))
        with self.assertRaises(ValueError):record_digest({**row,'care_course':'injected'})
