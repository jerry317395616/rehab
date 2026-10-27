import copy,unittest
from rehab.discipline_rules import project,work,revision,review_ready,transition,canonical,digest

def p():return dict(title='康复学科建设',company='TEST Company',starts_on='2026-01-01',ends_on='2026-12-31',objective='TEST 调研、设计与运营',team=[dict(user='coord@example.invalid',role='Coordinator',responsibility='统筹')],native_project='')
def w():return dict(title='TEST 文案',kind='Content',assigned_to='editor@example.invalid',due_on='2026-10-01',brief='TEST 改进文案并说明修改依据',native_task='')
def r():return dict(summary='TEST 成果摘要',body='TEST <script>literal</script>',assets=[],references=[],rights_basis='Original',rights_note='TEST 原创内容',no_patient_information=True,performed_on='',participant_count=0)

class DisciplineRules(unittest.TestCase):
 def test_project_canonical_roundtrip(self):self.assertEqual(project(canonical(project(p()))),project(p()))
 def test_missing_coordinator_rejected(self):v=p();v['team'][0]['role']='Editor';self.assertRaises(ValueError,project,v)
 def test_duplicate_member_rejected(self):v=p();v['team']*=2;self.assertRaises(ValueError,project,v)
 def test_unknown_member_role_rejected(self):v=p();v['team'][0]['role']='Administrator';self.assertRaises(ValueError,project,v)
 def test_reversed_period_rejected(self):v=p();v['ends_on']='2025-12-31';self.assertRaises(ValueError,project,v)
 def test_unbounded_period_rejected(self):v=p();v['ends_on']='2030-12-31';self.assertRaises(ValueError,project,v)
 def test_company_operator_rejected(self):v=p();v['company']=['like','%'];self.assertRaises(ValueError,project,v)
 def test_unknown_project_field_rejected(self):v=p();v['permissions']='all';self.assertRaises(ValueError,project,v)
 def test_actual_calendar_date_required(self):v=w();v['due_on']='2026-02-30';self.assertRaises(ValueError,work,v)
 def test_unsupported_work_category_rejected(self):v=w();v['kind']='Prescription';self.assertRaises(ValueError,work,v)
 def test_literal_authored_text_retained(self):self.assertEqual(revision(r())['body'],'TEST <script>literal</script>')
 def test_patient_info_requires_explicit_boolean(self):
  for x in [False,'true','false',1,0,None]:
   with self.subTest(value=x):v=r();v['no_patient_information']=x;self.assertRaises(ValueError,revision,v)
 def test_integer_participants_only(self):
  for x in [-1,True,'12',1.2,1000001]:
   with self.subTest(value=x):v=r();v['participant_count']=x;self.assertRaises(ValueError,revision,v)
 def test_duplicate_asset_rejected(self):v=r();v['assets']=['TEST_asset']*2;self.assertRaises(ValueError,revision,v)
 def test_reference_cannot_target_patient(self):v=r();v['references']=[dict(doctype='Patient',name='TEST_patient')];self.assertRaises(ValueError,revision,v)
 def test_duplicate_reference_rejected(self):v=r();v['references']=[dict(doctype='Project',name='TEST_project')]*2;self.assertRaises(ValueError,revision,v)
 def test_asset_changes_digest(self):v=r();a=digest(revision(v));v['assets']=['TEST_asset'];self.assertNotEqual(a,digest(revision(v)))
 def test_brand_requires_actual_asset(self):self.assertRaises(ValueError,review_ready,'Brand',revision(r()),[],False)
 def test_video_requires_playable_video(self):v=r();v['assets']=['TEST_pdf'];self.assertRaises(ValueError,review_ready,'Video',revision(v),['Document'],False)
 def test_education_requires_current_clinical_content(self):self.assertRaises(ValueError,review_ready,'Education',revision(r()),[],False)
 def test_live_record_requires_date_and_recording(self):
  v=r();v['assets']=['TEST_image'];v['performed_on']='2026-10-01';self.assertRaises(ValueError,review_ready,'LiveService',revision(v),['Image'],False)
 def test_recording_and_date_accept_only_record_validation(self):
  v=r();v['assets']=['TEST_video'];v['performed_on']='2026-10-01';self.assertIsNone(review_ready('LiveService',revision(v),['Video'],False))
 def test_authorized_review_transition(self):self.assertEqual(transition('In Review','approve'),'Approved')
 def test_draft_cannot_be_directly_approved(self):self.assertRaises(ValueError,transition,'Draft','approve')
 def test_withdrawn_cannot_be_reactivated(self):self.assertRaises(ValueError,transition,'Withdrawn','approve')
 def test_oversized_body_rejected(self):v=r();v['body']='x'*60001;self.assertRaises(ValueError,revision,v)
 def test_reference_sorting_is_deterministic(self):
  v=r();v['references']=[dict(doctype='Task',name='b'),dict(doctype='Project',name='a')];a=revision(v);v['references'].reverse();self.assertEqual(a,revision(v))

if __name__=='__main__':unittest.main()
