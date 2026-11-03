import copy,json,unittest
from rehab.execution_rules import SCHEMA,RUN
from rehab.onsite_rules import canonical,digest
from rehab.insurance_history_rules import assemble
from rehab.insurance_execution_rules import seal_source,reconcile
from rehab.insurance_care_rules import project_clinical
from rehab.insurance_fact_rules import assemble_facts
from test_insurance_history_rules import fixture
from test_insurance_fact_rules import p


def execution_fixture(state='Ended',paired=True):
    c,r=fixture();c.update(time_zone='Asia/Shanghai',timezone_configured=True)
    t=r['tasks'][0];t.update(accepted_at='2026-10-26 09:55:00',room='ROOM',equipment=None,equipment_asset=None,execution_schema=SCHEMA)
    context=dict(schema='onsite-check-v1',task=dict(t,status='Accepted'),episode=dict(name='PRIVATE-EP'),encounter='ip:PRIVATE-VISIT',order=dict(name='O',private_risks=['PRIVATE-RISK']),patient=dict(name='P'))
    run=dict(name='RUN',schema_version=SCHEMA,treatment_task='K',patient='P',company='C',rehab_order='O',actor='therapist',episode='PRIVATE-EP',encounter_key='ip:PRIVATE-VISIT',status=state,actual_start='2026-10-26 10:00:00',actual_end=None if state=='Running' else '2026-10-26 10:30:00',identity_check='PRIVATE-CHECK',risk_check='PRIVATE-RISK-CHECK',context_digest=digest(context),snapshot_json=canonical(dict(context=context)))
    if not paired:r['sessions']=[];r['items']=[];r['invoices']=[];t.update(status='Not Completed' if state=='Interrupted' else 'Accepted',therapy_session=None)
    r['executions']=[seal_source(t,run,c['as_of'])]
    return c,r,run


class InsuranceExecutionHistory(unittest.TestCase):
    def test_paired_sources_are_one_service_and_one_fee(self):
        c,r,_=execution_fixture();h=assemble(c,r)
        self.assertTrue(h['source_complete']);self.assertEqual((h['counts']['actual_services'],h['counts']['actual_executions'],h['counts']['unreconciled_executions']),(1,1,0))
        self.assertEqual(h['services'][0]['execution_source'],'RUN');self.assertEqual(h['execution_records'][0]['native_session'],'S');self.assertEqual(len(h['charges']),1)
        self.assertFalse(h['execution_records'][0]['billable_service_created'])

    def test_unpaired_execution_is_not_zero_history_or_a_billable_service(self):
        for state,code in [('Ended','execution_pending_native'),('Running','execution_running'),('Interrupted','execution_interrupted')]:
            with self.subTest(state=state):
                c,r,_=execution_fixture(state,False);h=assemble(c,r)
                self.assertFalse(h['source_complete']);self.assertIsNone(h['financial_totals']);self.assertEqual(h['services'],[]);self.assertEqual(h['plans'],[]);self.assertEqual(h['charges'],[])
                self.assertEqual(h['counts']['actual_executions'],1);self.assertEqual(h['counts']['unreconciled_executions'],1);self.assertIn(code,[i['code'] for i in h['issues']])
                if state=='Running':self.assertIsNone(h['execution_records'][0]['actual_end']);self.assertIsNone(h['execution_records'][0]['minutes'])

    def test_interrupted_not_completed_task_retains_actual_duration(self):
        c,r,run=execution_fixture('Interrupted',False);run['actual_end']='2026-10-26 10:07:00';r['executions']=[seal_source(r['tasks'][0],run,c['as_of'])]
        h=assemble(c,r);self.assertEqual(h['execution_records'][0]['minutes'],'7');self.assertEqual(r['tasks'][0]['status'],'Not Completed')

    def test_private_context_and_check_contents_never_enter_evidence_or_history(self):
        c,r,_=execution_fixture();out=json.dumps([r['executions'],assemble(c,r)],ensure_ascii=False)
        for private in ('PRIVATE-','snapshot_json','identity_check','risk_check','context_digest'):
            self.assertNotIn(private,out)

    def test_tampered_private_source_cannot_be_sealed(self):
        c,r,run=execution_fixture();run['context_digest']='0'*64
        with self.assertRaises(ValueError):seal_source(r['tasks'][0],run,c['as_of'])

    def test_projected_task_or_actor_cannot_change_after_validation(self):
        for changes in (dict(assigned_to='other'),dict(room='elsewhere'),dict(equipment_asset='new-asset'),dict(accepted_at='2026-10-26 09:56:00'),dict(therapy_type='other')):
            c,r,_=execution_fixture();r['tasks'][0].update(changes)
            with self.subTest(changes=changes),self.assertRaises(ValueError):assemble(c,r)

    def test_duplicate_runs_are_not_silently_deduplicated(self):
        c,r,_=execution_fixture();second=copy.deepcopy(r['executions'][0]);second['name']='RUN2';r['executions'].append(second)
        with self.assertRaises(ValueError):assemble(c,r)

    def test_mismatched_native_and_open_or_interrupted_full_sessions_block(self):
        c,r,_=execution_fixture();r['sessions'][0]['duration']='29'
        h=assemble(c,r);self.assertFalse(h['source_complete']);self.assertIn('execution_native_mismatch',[i['code'] for i in h['issues']])
        for state in ('Running','Interrupted'):
            c,r,run=execution_fixture();run.update(status=state,actual_end=None if state=='Running' else run['actual_end']);r['tasks'][0]['status']='Accepted';r['executions']=[seal_source(r['tasks'][0],run,c['as_of'])]
            self.assertFalse(assemble(c,r)['source_complete'])

    def test_new_native_requires_execution_legacy_record_remains_compatible(self):
        c,r,_=execution_fixture();r['executions']=[];h=assemble(c,r)
        self.assertFalse(h['source_complete']);self.assertIn('missing_execution_source',[i['code'] for i in h['issues']])
        r['tasks'][0]['execution_schema']=None;self.assertTrue(assemble(c,r)['source_complete'])

    def test_unresolved_other_execution_blocks_complete_policy_history(self):
        c,r,run=execution_fixture();t=copy.deepcopy(r['tasks'][0]);t.update(name='K2',status='Accepted',therapy_session=None);r['tasks'].append(t)
        ctx=json.loads(run['snapshot_json'])['context'];ctx['task'].update(name='K2',status='Accepted');run.update(name='RUN2',treatment_task='K2',context_digest=digest(ctx),snapshot_json=canonical(dict(context=ctx)))
        r['executions'].append(seal_source(t,run,c['as_of']));h=assemble(c,r)
        collected=dict(anchor=dict(kind='session',name='S',company='C',patient='P'),history=h,evidence=dict(records={'Rehab Order':r['orders'],'Therapy Type':r['therapies'],'Sales Invoice Item':r['items']}))
        built=assemble_facts(p(),collected)
        self.assertFalse(built['facts']['history_complete']);self.assertTrue(any(i['source_type']==RUN for i in built['unresolved_issues']))
        self.assertEqual(len([e for e in built['facts']['history'] if e['domain']=='Service']),1)

    def test_exact_current_clinical_intent_resolves_only_its_own_run(self):
        c,r,_=execution_fixture(paired=False);r.update(clinical_records=[],nursing_tasks=[])
        d=dict(name='CR',rehab_order='O',patient='P',company='C',treatment_task='K',therapy_type='T',kind='TCM',docstatus='0',status='Draft',recorded_by='therapist',actual_start='2026-10-26 10:00:00',actual_end='2026-10-26 10:30:00')
        h,raw,service=project_clinical(assemble(c,r),r,d)
        self.assertTrue(h['source_complete']);self.assertEqual(len(h['services']),1);self.assertEqual(raw['sessions'],[])
        self.assertEqual(h['execution_records'][0]['clinical_intent'],'CR');self.assertIsNone(h['execution_records'][0]['native_session'])
        # Reconciliation outside the explicit private intent cannot certify it.
        self.assertFalse(reconcile(h,raw)['source_complete'])

    def test_overrun_current_intent_uses_actual_interval_not_planned_finish(self):
        c,r,run=execution_fixture(paired=False);run['actual_end']='2026-10-26 10:45:00';r['executions']=[seal_source(r['tasks'][0],run,c['as_of'])];r.update(clinical_records=[],nursing_tasks=[])
        d=dict(name='CR',rehab_order='O',patient='P',company='C',treatment_task='K',therapy_type='T',kind='TCM',recorded_by='therapist',actual_start=run['actual_start'],actual_end=run['actual_end'])
        h,_,service=project_clinical(assemble(c,r),r,d);self.assertTrue(h['source_complete']);self.assertEqual(service['minutes'],'45')
        d['actual_end']='2026-10-26 10:30:00'
        with self.assertRaises(ValueError):project_clinical(assemble(c,r),r,d)

    def test_partial_or_running_execution_cannot_become_normal_clinical_intent(self):
        for state in ('Running','Interrupted'):
            c,r,_=execution_fixture(state,False);r.update(clinical_records=[],nursing_tasks=[])
            d=dict(name='CR',rehab_order='O',patient='P',company='C',treatment_task='K',therapy_type='T',kind='TCM',recorded_by='therapist',actual_start='2026-10-26 10:00:00',actual_end='2026-10-26 10:30:00')
            with self.assertRaises(ValueError):project_clinical(assemble(c,r),r,d)


if __name__=='__main__':unittest.main()
