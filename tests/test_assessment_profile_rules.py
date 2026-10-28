"""Synthetic scoring definitions, never a clinical scale or treatment recommendation."""
import copy,json,unittest
from rehab.assessment_rules import build_snapshot,base_snapshot,snapshot_from_task,score_responses,digest
from rehab.assessment_profile_rules import SCHEMA,ALGORITHM,NATIVE_FIELD,normalize,exported,apply_profile,frozen_snapshot

def template():return dict(name='TEST_SCALE',assessment_description='TEST original software fixture',scale_min=0,scale_max=4,parameters=[dict(assessment_parameter='TEST_A'),dict(assessment_parameter='TEST_B')])
def content():
 base=base_snapshot(template())
 return dict(schema=SCHEMA,title='TEST per-item scoring',source_reference='TEST explicit synthetic criteria, no clinical meaning',base_snapshot=base,base_digest=digest(base),items=[dict(idx=1,parameter='TEST_A',description='TEST choose exact score',kind='Choices',minimum=None,maximum=None,options=[dict(score=0,label='TEST zero'),dict(score=5,label='TEST five'),dict(score=10,label='TEST ten')]),dict(idx=2,parameter='TEST_B',description='TEST independent range',kind='Range',minimum=1,maximum=3,options=[])])
def snapshot():return apply_profile(base_snapshot(template()),exported(content(),'TEST_PROFILE',1))
def answers(a=0,b=3):return [dict(idx=1,answered=1,score=a),dict(idx=2,answered=1,score=b)]

class ProfileScoringContracts(unittest.TestCase):
 def test_native_v1_without_profile_keeps_exact_original_shape(self):
  native=template();self.assertEqual(build_snapshot(native),base_snapshot(native));self.assertNotIn('scoring_profile',build_snapshot(native))
 def test_native_published_profile_applies_exact_independent_scoring(self):
  value=build_snapshot({**template(),NATIVE_FIELD:json.dumps(exported(content(),'TEST_PROFILE',1))});self.assertEqual(value,snapshot());self.assertEqual(value['algorithm'],ALGORITHM);self.assertEqual(value['parameters'][1]['minimum_score'],1)
 def test_zero_and_gapped_choice_scores_remain_distinct_from_unanswered(self):
  self.assertEqual(score_responses(snapshot(),answers(),True)[1],3)
  for invalid in (1,4,6,9):self.assertRaises(ValueError,score_responses,snapshot(),answers(invalid),True)
  value=answers();value[0]=dict(idx=1,answered=0,score=None);self.assertEqual(score_responses(snapshot(),value)[1],3);self.assertRaises(ValueError,score_responses,snapshot(),value,True)
 def test_each_range_enforced_independently(self):
  for invalid in (0,4,True,1.5):self.assertRaises(ValueError,score_responses,snapshot(),answers(5,invalid),True)
 def test_immutable_task_round_trip_preserves_complete_definition(self):
  s=snapshot();task=dict(assessment_template=s['template'],template_description=s['description'],score_algorithm=s['algorithm'],scale_min=s['scale_min'],scale_max=s['scale_max'],scoring_profile_json=json.dumps(s['scoring_profile']),responses=[{**{k:v for k,v in p.items() if k!='allowed_scores'},'allowed_scores_json':json.dumps(p['allowed_scores'])} for p in s['parameters']]);self.assertEqual(snapshot_from_task(task),s);self.assertEqual(frozen_snapshot(snapshot_from_task(task)),s)
 def test_native_child_document_with_get_only_preserves_options(self):
  from rehab.assessment_profile_rules import score_options
  class ChildDocument:
   def get(self,key):return json.dumps(content()['items'][0]['options']) if key=='allowed_scores_json' else None
  self.assertEqual(score_options(ChildDocument()),content()['items'][0]['options'])
 def test_changed_original_template_blocks_reusing_old_profile(self):
  native=template();native['parameters'][0]['assessment_parameter']='TEST_CHANGED';self.assertRaises(ValueError,apply_profile,base_snapshot(native),exported(content(),'TEST_PROFILE',1))
 def test_changed_labels_bounds_or_profile_id_change_semantic_digest(self):
  a=snapshot();b=copy.deepcopy(a);b['parameters'][0]['allowed_scores'][0]['label']='TEST changed';self.assertNotEqual(digest(a),digest(b));self.assertRaises(ValueError,frozen_snapshot,b)
  c=content();c['items'][0]['options'][0]['label']='TEST revised';self.assertNotEqual(digest(a),digest(apply_profile(base_snapshot(template()),exported(c,'TEST_PROFILE',1))))
 def test_duplicate_or_missing_native_items_and_extra_fields_rejected(self):
  for mutate in (lambda c:c['items'].pop(),lambda c:c['items'][1].update(idx=1),lambda c:c['items'][1].update(parameter='TEST_A'),lambda c:c.update(sql='TEST forbidden'),lambda c:c['items'][0].update(python='TEST forbidden')):
   c=content();mutate(c);self.assertRaises(ValueError,normalize,c)
 def test_ambiguous_or_unsafe_score_definitions_rejected(self):
  for options in ([],[dict(score=True,label='TEST')],[dict(score=1.5,label='TEST')],[dict(score=0,label='')],[dict(score=0,label='TEST A'),dict(score=0,label='TEST B')]):
   c=content();c['items'][0]['options']=options;self.assertRaises(ValueError,normalize,c)
 def test_definition_authorship_version_and_content_digest_checked(self):
  value=exported(content(),'TEST_PROFILE',1);value['content_digest']='0'*64;self.assertRaises(ValueError,apply_profile,base_snapshot(template()),value)
  for number in (0,101,True):self.assertRaises(ValueError,exported,content(),'TEST_PROFILE',number)
 def test_withdrawal_marker_blocks_new_tasks_instead_of_native_fallback(self):
  self.assertRaisesRegex(ValueError,'停用',build_snapshot,{**template(),NATIVE_FIELD:json.dumps(dict(schema='rehab-assessment-profile-disabled-v1',definition='TEST_PROFILE',version=1))})
 def test_published_native_change_does_not_rewrite_existing_frozen_snapshot(self):
  old=snapshot();revised=content();revised['items'][0]['options'][1]['score']=7;new=apply_profile(base_snapshot(template()),exported(revised,'TEST_PROFILE_NEW',2));self.assertNotEqual(digest(old),digest(new));self.assertEqual(score_responses(old,answers(5),True)[1],8);self.assertRaises(ValueError,score_responses,new,answers(5),True)

if __name__=='__main__':unittest.main()
