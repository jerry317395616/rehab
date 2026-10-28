import unittest
from rehab.case_summary_rules import summary_facts

def row(section='assessments',scope='patient',**values):
 return dict(source=dict(section=section,name='source',modified='2026-10-28 12:00:00',scope=scope),values=values)

class CaseSummaryFacts(unittest.TestCase):
 def test_archived_zero_score_kept_without_outcome_inference(self):
  v=summary_facts([row(status='Completed',docstatus=1,total_score=0)])
  self.assertIn('记录总分：0',v['summary']['assessment']);self.assertEqual(v['summary']['goals'],'');self.assertEqual(v['summary']['outcome'],'')
 def test_pending_assessment_score_not_extracted(self):
  v=summary_facts([row(status='In Progress',docstatus=0,total_score=3)])
  self.assertNotIn('记录总分',v['summary']['assessment']);self.assertTrue(v['warnings'])
 def test_patient_scope_is_not_mislabeled_as_same_encounter(self):
  v=summary_facts([row()]);self.assertIn('未推定归属本次就诊',v['summary']['assessment'])
  self.assertIn('本次住院',summary_facts([row(scope='encounter')])['summary']['assessment'])
 def test_schedule_is_not_an_actual_treatment(self):
  text=summary_facts([row('treatments',status='Completed',starts_at='2026-10-28 10:00:00')])['summary']['treatment']
  self.assertIn('排定开始',text);self.assertNotIn('实际开始',text)
 def test_missing_values_are_not_defaulted_to_zero(self):
  text=summary_facts([row('orders',sessions_planned=None)])['summary']['treatment'];self.assertNotIn('计划次数',text)
  self.assertIn('计划次数：0',summary_facts([row('orders',sessions_planned=0)])['summary']['treatment'])
 def test_only_archived_specialty_end_time_extracted(self):
  self.assertNotIn('记录实际结束时间',summary_facts([row('clinical_records',status='Draft',actual_end='time')])['summary']['treatment'])
  self.assertIn('记录实际结束时间：time',summary_facts([row('clinical_records',status='Submitted',actual_end='time')])['summary']['treatment'])
 def test_followup_is_existing_plan_without_new_advice(self):
  v=summary_facts([row('followups',title='已登记计划',status='Active')]);self.assertIn('已登记随访计划',v['summary']['followup']);self.assertEqual(v['summary']['outcome'],'')
 def test_excess_length_or_rows_rejected_without_truncation(self):
  for rows in ([],[row()]*31,[row('notes',clinical_note_type='x'*8001)]):
   with self.subTest(rows=len(rows)),self.assertRaises(ValueError):summary_facts(rows)
 def test_unrecognized_source_cannot_dump_arbitrary_fields(self):
  with self.assertRaises(ValueError):summary_facts([row('users',password='private')])
  self.assertNotIn('private',str(summary_facts([row(password='private')])))

if __name__=='__main__':unittest.main()
