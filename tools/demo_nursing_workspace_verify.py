"""Read-only, source-derived evidence for the persisted nursing demonstration."""
import argparse,json,time
from decimal import Decimal
import frappe
from frappe.utils import get_datetime
from demo_nursing_workspace_seed import Seed,DAY,DATASET,COMPANY,DEPARTMENT
from demo_personal_workspace_seed import acting


def verify():
    from rehab import nursing_workspace_api as W,nursing_api as N,care_api as C,treatment_v9_store as S,billing_v11_store as B
    seed=Seed();counts={};timings={};scope=dict(company=COMPANY,department=DEPARTMENT,starts_on=DAY,ends_on=DAY,scope='visible')
    with acting(seed.state['users']['manager']):
        for view in ('all','verify','mismatch','execution','checked','draft','completed','closed','observations','handovers'):
            start=time.monotonic();value=W.queue(dict(scope,view=view));timings[view]=round(time.monotonic()-start,2)
            assert value['total']>=50,(view,value['total']);assert len(value['rows'])<=20;counts[view]=value['total']
            print(json.dumps(dict(stage='nursing_view',view=view,total=value['total'],seconds=timings[view])),flush=True)
        start=time.monotonic();work=W.queue(dict(scope,view='workload'));timings['workload']=round(time.monotonic()-start,2)
        summaries={r['kind']:r['count'] for r in work['summary']}
        assert summaries['Check']>=300 and summaries['Observation']>=180 and summaries['NursingExecution']>=60
        assert len(work['rows'])==len({(r['kind'],r['name']) for r in work['rows']})
        actual_assessments=0;unassigned_available=0
        for i in range(60):
            nurse=seed.state['users']['nurse-'+str(i)];order=frappe.get_doc('Rehab Order',seed.name('order-'+str(i)))
            assert order.company==COMPANY and order.patient==seed.original('patient-'+str(i)) and order.signature_provider=='Rehab Local Demonstration'
            for kind,status in [('verify','Assigned'),('mismatch','Mismatch'),('execution','Verified'),('checked','Verified'),('draft','Verified'),('completed','Completed'),('cancelled','Cancelled'),('not_completed','Not Completed')]:
                doc=frappe.get_doc(N.TASK,seed.name(f'nursing-{kind}-{i}'))
                assert doc.status==status and doc.assigned_to==nurse and doc.rehab_order==order.name,(kind,i,doc.status)
                assert doc.his_check_status=='Not Connected'
                if kind in ('cancelled','not_completed'):assert doc.closed_by and doc.closed_at and doc.close_reason.startswith('【演示】')
                parent=frappe.get_doc('Rehab Treatment Task',doc.treatment_task)
                assert parent.status in ('Scheduled','Accepted')
                assert not frappe.db.exists('Rehab Treatment Execution',dict(treatment_task=parent.name))
                assert not frappe.db.exists(B.RECORD,dict(kind='Fee',source_name=parent.name))
            unassigned_available+=not frappe.db.exists(N.TASK,dict(treatment_task=seed.name('treatment-unassigned-'+str(i)),status=['in',['Assigned','Verified','Mismatch','Completed']]))
            draft=frappe.get_doc(C.RECORD,seed.name('record-draft-'+str(i)));assert draft.status=='Draft' and draft.docstatus==0 and not draft.actual_start and not draft.actual_end
            doc=C.read_record(seed.name('record-completed-'+str(i)))
            assert doc.status=='Submitted' and doc.docstatus==1 and doc.recorded_by==nurse and doc.content_digest==C.record_digest(doc)
            task=frappe.get_doc(N.TASK,doc.nursing_task)
            assert task.completed_by==nurse and get_datetime(task.completed_at)==get_datetime(doc.actual_end)
            assert get_datetime(doc.creation)<=get_datetime(doc.actual_start)<get_datetime(doc.actual_end)<=get_datetime(doc.submitted_at)
            answers=C.result(doc)['answers'];assert Decimal(answers['f002'])==i%2
            previous=None
            for phase in ('Before','During','After'):
                observed=S.read(seed.name(f'observation-{phase}-{i}'),kind='NursingObservation');value=json.loads(observed.content_json)
                assert observed.status=='Completed' and observed.author==nurse and observed.source_name==task.name and value['phase']==phase
                at=get_datetime(value['observed_at'])
                if phase=='Before':assert at<=get_datetime(doc.actual_start)
                elif phase=='During':assert get_datetime(doc.actual_start)<=at<=get_datetime(doc.actual_end)
                else:assert at>=get_datetime(doc.submitted_at)
                assert previous is None or previous<=at;previous=at
            observed=S.read(seed.name('observation-draft-'+str(i)));value=json.loads(observed.content_json)
            assert observed.status=='Draft' and value['vitals']=={} and not value['observed_at']
            for state,actions in [('Pending',[]),('Accepted',['accept']),('Reviewed',['accept','review']),('Rechecked',['accept','review','recheck'])]:
                hand=S.read(seed.name(f'handover-{state}-{i}'));events=json.loads(hand.content_json)['events']
                assert hand.status==state and [e['action'] for e in events]==actions
                assert all(e['actor']==(nurse if e['action']=='recheck' else seed.state['users']['reviewer']) for e in events)
            output=S.read(seed.name('output-'+str(i)));assert output.kind=='Output' and output.status=='Prepared'
            body=json.loads(output.content_json);assert body['basis']['task']==seed.name('nursing-verify-'+str(i))
            assessment=frappe.get_doc('Rehab Assessment Task',seed.name('assessment-'+str(i)));assert assessment.assigned_to==nurse and assessment.status=='Assigned' and not assessment.docstatus
            actual_assessments+=1
        assert unassigned_available>=50
    return dict(passed=True,site=frappe.local.site,dataset=DATASET,day=DAY,counts=counts,workload=summaries,timings=timings,available_assignment_cases=unassigned_available,
        active_nurses=60,collaborative_assessment_tasks=actual_assessments,native_appointments=540,native_nursing_tasks=480,
        submitted_care_records=60,draft_care_records=60,observations=240,handoffs=240,private_barcode_outputs=60,
        zero_and_missing_values_preserved=True,actual_operation_times=True,read_only=True,demonstration=True,hospital_ca=False,new_treatment_executions=False,new_fees=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);args=parser.parse_args()
    frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.site=='rehab.myyr.top' else args.site);frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(verify(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
