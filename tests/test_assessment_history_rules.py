import copy,json,unittest
from datetime import datetime
from rehab.assessment_history_rules import record,chronological,previous,episode_filters,stamp
from rehab.assessment_rules import base_snapshot,digest
from rehab.assessment_profile_rules import SCHEMA,exported,apply_profile

NOW=datetime(2026,10,28,15)
def task(name='TEST_1',actual='2026-10-28 10:00:00',submitted='2026-10-28 12:00:00',ip='TEST_IP'):
 base=base_snapshot(dict(name='TEST_SCALE',scale_min=0,scale_max=4,assessment_description='TEST only',parameters=[dict(assessment_parameter='TEST A'),dict(assessment_parameter='TEST B')]))
 return dict(name=name,patient='TEST_PATIENT',company='TEST_COMPANY',care_setting='Inpatient',inpatient_record=ip,patient_encounter='',template_name_snapshot='TEST_SCALE',template_description=base['description'],score_algorithm=base['algorithm'],scale_min=0,scale_max=4,template_digest=digest(base),responses=[{**p,'answered':1,'score':i} for i,p in enumerate(base['parameters'])],total_score=1,status='Completed',docstatus=1,stage='Initial',assessed_at=actual,submitted_at=submitted,submitted_by='TEST_DOCTOR',conclusion='TEST finding',recommendations='TEST plan')
def native(ip='TEST_IP'):
 return dict(name=ip,patient='TEST_PATIENT',company='TEST_COMPANY',status='Admitted',docstatus=0,admitted_datetime='2026-10-28 08:00:00',discharge_datetime=None)
def value(**kwargs):return record(task(**kwargs),native(kwargs.get('ip','TEST_IP')) if kwargs.get('ip','TEST_IP') else None,NOW)[0]

class AssessmentHistoryRules(unittest.TestCase):
 def test_late_entry_sorts_by_actual_time_not_archival_order(self):
  a=value(name='TEST_A',actual='2026-10-28 10:00:00',submitted='2026-10-28 14:00:00');b=value(name='TEST_B',actual='2026-10-28 11:00:00',submitted='2026-10-28 12:00:00')
  self.assertEqual([r['name'] for r in chronological([b,a])],['TEST_A','TEST_B'])
 def test_missing_actual_time_stays_missing_and_outside_delta(self):
  unknown=value(name='TEST_UNKNOWN',actual=None);known=value(name='TEST_KNOWN');self.assertIsNone(unknown['assessed_at']);self.assertEqual(chronological([unknown,known])[-1]['name'],'TEST_UNKNOWN');self.assertEqual(previous([unknown,known]),{})
 def test_default_unlinked_does_not_invent_a_shared_episode(self):
  data=task(ip='');self.assertEqual(episode_filters(data,'episode'),{'name':'TEST_1'});self.assertEqual(episode_filters(data,'patient'),{});self.assertEqual(previous([value(name='TEST_A',ip=''),value(name='TEST_B',ip='',actual='2026-10-28 11:00:00')]),{})
 def test_scope_is_explicit_and_never_matches_other_episode(self):
  self.assertEqual(episode_filters(task(),'episode'),{'inpatient_record':'TEST_IP','patient_encounter':['is','not set']})
  self.assertRaises(ValueError,episode_filters,task(),'all')
 def test_native_patient_company_and_cancelled_episode_must_agree(self):
  for k,v in [('patient','OTHER'),('company','OTHER'),('name','OTHER'),('docstatus',2)]:
   n=native();n[k]=v
   with self.subTest(k=k),self.assertRaises(ValueError):record(task(),n,NOW)
 def test_actual_time_must_be_inside_real_episode_and_before_archive(self):
  for actual in ('2026-10-28 07:59:59','2026-10-28 12:00:01','2026-10-28 16:00:00'):
   with self.subTest(actual=actual),self.assertRaises(ValueError):record(task(actual=actual),native(),NOW)
  n=native();n.update(status='Discharged',discharge_datetime=None);self.assertRaises(ValueError,record,task(),n,NOW)
 def test_wrong_outpatient_date_is_rejected(self):
  t=task(ip='');t.update(care_setting='Outpatient',patient_encounter='TEST_PE');n=dict(name='TEST_PE',patient='TEST_PATIENT',company='TEST_COMPANY',docstatus=0,encounter_date='2026-10-27');self.assertRaises(ValueError,record,t,n,NOW)
 def test_frozen_score_or_total_mismatch_is_rejected(self):
  for mutate in (lambda t:t.update(total_score=2),lambda t:t['responses'][0].update(maximum_score=10),lambda t:t['responses'][0].update(answered=0,score=None)):
   t=task();mutate(t);self.assertRaises(ValueError,record,t,native(),NOW)
 def test_only_real_archived_records_enter_history(self):
  for change in (dict(status='Assigned'),dict(docstatus=0),dict(submitted_by=''),dict(submitted_at=None)):
   t=task();t.update(change);self.assertRaises(ValueError,record,t,native(),NOW)
 def test_record_digest_covers_actual_scores_notes_and_observation_time(self):
  original=value();changed=task();changed['conclusion']='TEST revised';self.assertNotEqual(original['record_digest'],record(changed,native(),NOW)[0]['record_digest'])
  self.assertNotEqual(original['record_digest'],value(actual='2026-10-28 09:00:00')['record_digest'])
 def test_gapped_scoring_preserves_selected_zero_label(self):
  t=task();base=base_snapshot(dict(name='TEST_SCALE',scale_min=0,scale_max=4,assessment_description='TEST only',parameters=[dict(assessment_parameter='TEST A'),dict(assessment_parameter='TEST B')]))
  c=dict(schema=SCHEMA,title='TEST scoring',source_reference='TEST synthetic',base_snapshot=base,base_digest=digest(base),items=[dict(idx=1,parameter='TEST A',description='TEST literal <img src=x>',kind='Choices',minimum=None,maximum=None,options=[dict(score=0,label='TEST zero <img src=x>'),dict(score=10,label='TEST ten')]),dict(idx=2,parameter='TEST B',description='TEST range',kind='Range',minimum=1,maximum=3,options=[])])
  s=apply_profile(base,exported(c,'TEST_PROFILE',1));t.update(score_algorithm=s['algorithm'],scale_min=s['scale_min'],scale_max=s['scale_max'],template_digest=digest(s),scoring_profile_json=json.dumps(s['scoring_profile']),responses=[{**{k:v for k,v in p.items() if k!='allowed_scores'},'allowed_scores_json':json.dumps(p['allowed_scores']),'answered':1,'score':i} for i,p in enumerate(s['parameters'])])
  actual,_=record(t,native(),NOW);self.assertEqual(actual['responses'][0]['selected_label'],'TEST zero <img src=x>');self.assertEqual(actual['responses'][0]['allowed_values'],[0,10]);self.assertEqual(actual['total_score'],1)
 def test_delta_requires_same_company_version_and_known_visit(self):
  a=value(name='TEST_A');b=value(name='TEST_B',actual='2026-10-28 11:00:00');b['total_score']=3;b['scores']=[2,1]
  self.assertEqual(previous([b,a])['TEST_B'],dict(name='TEST_A',difference=2));self.assertEqual(previous([b,a],1)['TEST_B']['difference'],2)
  for key,value_ in [('company','OTHER'),('template_digest','OTHER'),('episode',dict(kind='Inpatient',inpatient_record='OTHER',patient_encounter=''))]:
   changed=copy.deepcopy(b);changed[key]=value_;self.assertEqual(previous([a,changed]),{})
 def test_simultaneous_observations_are_not_arbitrarily_ordered_for_delta(self):
  rows=[value(name='TEST_A'),value(name='TEST_B'),value(name='TEST_C',actual='2026-10-28 11:00:00')];self.assertEqual(previous(rows),{})
 def test_zero_and_negative_scores_are_not_lost(self):
  a=value(name='TEST_A');b=value(name='TEST_B',actual='2026-10-28 11:00:00');a.update(total_score=0,scores=[0,0]);b.update(total_score=-2,scores=[-1,-1]);self.assertEqual(previous([a,b])['TEST_B']['difference'],-2)
 def test_unknown_metrics_and_non_timestamps_are_rejected(self):
  for metric in (-1,True,3,'1'):self.assertRaises(ValueError,previous,[value()],metric)
  for value_ in ('2026-10-28','20261028T100000','2026-10-28 10:00:00+00:00'):
   self.assertRaises(ValueError,stamp,value_,'TEST')

if __name__=='__main__':unittest.main()
