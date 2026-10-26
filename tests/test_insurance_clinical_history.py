import copy,unittest
from rehab.insurance_history_rules import assemble,clinical_sources
from test_insurance_history_rules import fixture


class ClinicalHistoryCorroboration(unittest.TestCase):
    def result(self,edit=lambda r:None):
        c,r=fixture()
        r['clinical_records']=[dict(name='CR',patient='P',company='C',treatment_task='K',therapy_type='T',kind='TCM',docstatus='1',status='Submitted',recorded_by='therapist',actual_start='2026-10-26 10:00:00',actual_end='2026-10-26 10:30:00',content_digest='test-explicit-original-digest')]
        r['nursing_tasks']=[];edit(r)
        return clinical_sources(assemble(c,r),r)
    def problem(self,edit,code):
        h=self.result(edit);self.assertFalse(h['source_complete']);self.assertIsNone(h['financial_totals']);self.assertIn(code,[x['code'] for x in h['issues']]);return h
    def test_specialty_form_corroborates_one_actual_service(self):
        h=self.result();self.assertTrue(h['source_complete']);self.assertEqual(len(h['services']),1);self.assertEqual(h['counts']['clinical_records'],1);self.assertEqual(h['financial_totals'][0]['submitted_net_qty'],'1')
    def test_submitted_form_without_native_service_is_unknown(self):
        self.problem(lambda r:(r['sessions'].clear(),r['items'].clear(),r['invoices'].clear(),r['tasks'][0].update(status='Accepted',therapy_session=None)),'clinical_record_without_actual_service')
    def test_draft_and_cancelled_forms_never_prove_zero_history(self):
        for state,status in [('0','Draft'),('2','Cancelled')]:
            self.problem(lambda r:r['clinical_records'][0].update(docstatus=state,status=status),'uncertain_clinical_record')
    def test_specialty_exact_times_must_match_real_service(self):
        self.problem(lambda r:r['clinical_records'][0].update(actual_end='2026-10-26 10:29:59'),'clinical_record_without_actual_service')
    def test_actual_form_identity_and_context_are_required(self):
        self.problem(lambda r:r['clinical_records'][0].update(recorded_by=None),'clinical_record_identity')
        self.problem(lambda r:r['clinical_records'][0].update(patient='OTHER'),'clinical_record_context')
    def test_duplicate_specialty_forms_are_preserved_as_unknown(self):
        def edit(r):
            duplicate=copy.deepcopy(r['clinical_records'][0]);duplicate['name']='CR2';r['clinical_records'].append(duplicate)
        h=self.problem(edit,'duplicate_specialty_record');self.assertEqual(len(h['clinical_records']),2);self.assertEqual(len(h['services']),1)
    def nursing(self,r):
        r['nursing_tasks']=[dict(name='N',patient='P',company='C',treatment_task='K',therapy_type='T',status='Completed',completed_by='nurse',completed_at='2026-10-26 10:20:00')]
        r['clinical_records'][0].update(kind='Nursing',nursing_task='N',actual_start='2026-10-26 10:10:00',actual_end='2026-10-26 10:20:00')
    def test_nursing_is_within_service_and_not_an_extra_visit(self):
        h=self.result(self.nursing);self.assertTrue(h['source_complete']);self.assertEqual(len(h['services']),1);self.assertEqual(len(h['nursing_tasks']),1)
    def test_nursing_outside_service_is_not_assumed_complete(self):
        def edit(r):self.nursing(r);r['clinical_records'][0]['actual_end']='2026-10-26 10:31:00'
        self.problem(edit,'clinical_record_without_actual_service')
    def test_duplicate_nursing_forms_are_preserved_as_unknown(self):
        def edit(r):self.nursing(r);row=copy.deepcopy(r['clinical_records'][0]);row['name']='CR2';r['clinical_records'].append(row)
        self.problem(edit,'duplicate_nursing_record')
    def test_completed_nursing_needs_actual_actor_time_and_submitted_record(self):
        def edit(r):self.nursing(r);r['nursing_tasks'][0]['completed_by']=None
        self.problem(edit,'nursing_completion_without_record')
    def test_nursing_from_another_task_or_company_is_not_merged(self):
        def edit(r):self.nursing(r);r['nursing_tasks'][0]['company']='OTHER'
        self.problem(edit,'nursing_record_context')


if __name__=='__main__':unittest.main()
