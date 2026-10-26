import copy,unittest
from decimal import localcontext
from rehab.insurance_history_rules import assemble
from rehab.insurance_care_rules import project_clinical
from rehab.insurance_fact_rules import assemble_facts
from test_insurance_history_rules import fixture
from test_insurance_fact_rules import p


def intention(kind='TCM'):
    c,r=fixture();r['sessions']=[];r['items']=[];r['invoices']=[];r['tasks'][0].update(status='Accepted',therapy_session=None)
    d=dict(name='CR',rehab_order='O',patient='P',company='C',treatment_task='K',therapy_type='T',kind=kind,docstatus='0',status='Draft',recorded_by='therapist',actual_start='2026-10-26 10:00:00',actual_end='2026-10-26 10:30:00',content_digest=None)
    r['clinical_records']=[copy.deepcopy(d)];r['nursing_tasks']=[]
    if kind=='Nursing':
        d.update(nursing_task='N',recorded_by='nurse');r['clinical_records']=[copy.deepcopy(d)];r['nursing_tasks']=[dict(name='N',patient='P',company='C',treatment_task='K',therapy_type='T',assigned_to='nurse',status='Verified')]
    return c,r,d


class ClinicalIntentProjection(unittest.TestCase):
    def project(self,kind='TCM',edit=lambda c,r,d:None):
        c,r,d=intention(kind);edit(c,r,d);return project_clinical(assemble(c,r),r,d)
    def test_current_actual_intent_never_fabricates_a_native_session(self):
        c,r,d=intention();before=copy.deepcopy(r);h,projected,s=project_clinical(assemble(c,r),r,d)
        self.assertEqual(r,before);self.assertEqual(projected['sessions'],[]);self.assertEqual(s['source_type'],'Rehab Clinical Record');self.assertEqual(s['minutes'],'30');self.assertTrue(h['source_complete']);self.assertEqual(h['plans'],[])
        policy=p();source=dict(anchor=dict(kind='clinical',name='CR',company='C',patient='P'),history=h,evidence=dict(records={'Rehab Order':r['orders'],'Therapy Type':r['therapies'],'Sales Invoice Item':[]}))
        fact=assemble_facts(policy,source)['facts']['current'][0];self.assertEqual(fact['occurrence'],'clinical:CR');self.assertFalse(fact['planned']);self.assertEqual(fact['sessions'],'1');self.assertIsNone(fact['quantity'])
    def test_unknown_other_clinical_sources_are_not_silently_removed(self):
        def edit(c,r,d):
            task=copy.deepcopy(r['tasks'][0]);task.update(name='OTHER_TASK',starts_at='2026-10-26 11:00:00',ends_at='2026-10-26 11:30:00');r['tasks'].append(task)
            row=copy.deepcopy(d);row.update(name='OTHER',treatment_task='OTHER_TASK');r['clinical_records'].append(row)
        h,_,_=self.project(edit=edit);self.assertFalse(h['source_complete']);self.assertIn('uncertain_clinical_record',[x['code'] for x in h['issues']])
    def test_another_submitted_record_cannot_be_hidden_by_current_intent(self):
        def edit(c,r,d):row=copy.deepcopy(d);row.update(name='OTHER',status='Submitted',docstatus='1',content_digest='TEST');r['clinical_records'].append(row)
        for kind in ('TCM','Nursing'):self.assertRaises(ValueError,self.project,kind,edit)
    def test_complete_actual_clock_is_required(self):
        for changes in (dict(actual_start=None),dict(actual_end=None),dict(actual_end='2026-10-26 13:00:00'),dict(actual_start='2026-10-26 10:00:00+08:00')):
            self.assertRaises(ValueError,self.project,edit=lambda c,r,d:d.update(changes))
    def test_context_cannot_be_switched_by_intent(self):
        for changes in (dict(patient='OTHER'),dict(company='OTHER'),dict(rehab_order='OTHER'),dict(therapy_type='OTHER')):
            self.assertRaises(ValueError,self.project,edit=lambda c,r,d:d.update(changes))
    def test_nursing_source_keeps_actual_nurse_and_original_therapist_separate(self):
        h,raw,s=self.project('Nursing');self.assertTrue(h['source_complete']);self.assertEqual(s['assigned_to'],'therapist');self.assertEqual(raw['clinical_records'][0]['recorded_by'],'nurse');self.assertEqual(s['source_type'],'Rehab Clinical Record')
    def test_nursing_cannot_borrow_another_persons_task(self):
        self.assertRaises(ValueError,self.project,'Nursing',lambda c,r,d:r['nursing_tasks'][0].update(assigned_to='OTHER'))
    def test_nursing_inside_archived_specialty_is_not_a_second_treatment(self):
        def edit(c,r,d):
            t=copy.deepcopy(d);t.update(name='TCM',kind='TCM',recorded_by='therapist',nursing_task=None,docstatus='1',status='Submitted',content_digest='TEST original');r['clinical_records'].append(t);d.update(actual_start='2026-10-26 10:10:00',actual_end='2026-10-26 10:20:00')
        h,_,s=self.project('Nursing',edit);self.assertTrue(h['source_complete']);self.assertEqual(s['source_name'],'TCM');self.assertEqual(s['minutes'],'30');self.assertEqual(len(h['services']),1)
    def test_existing_native_service_is_reused_and_must_match_specialty_exactly(self):
        c,r,d=intention();original=fixture()[1]['sessions'];r['sessions']=original;h,_,s=project_clinical(assemble(c,r),r,d);self.assertTrue(h['source_complete']);self.assertEqual(s['source_type'],'Therapy Session');self.assertEqual(len(h['services']),1)
        d['actual_end']='2026-10-26 10:29:00';self.assertRaises(ValueError,project_clinical,assemble(c,r),r,d)
    def test_fractional_minutes_are_exact_under_foreign_decimal_context(self):
        with localcontext() as ctx:
            ctx.prec=3
            h,_,s=self.project(edit=lambda c,r,d:d.update(actual_end='2026-10-26 10:00:30'));self.assertEqual(s['minutes'],'0.5')


if __name__=='__main__':unittest.main()
