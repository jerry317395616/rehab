"""Read-only evidence for current tasks, source-derived ranks and active visits."""
import argparse,json,time
import frappe
from demo_department_workspace_seed import Seed,DAY,DATASET,COMPANY,DEPARTMENT
from demo_personal_workspace_seed import acting


def verify():
    from rehab import department_workspace_api as W,workbench_v15_tasks as T
    from rehab import operations_v13_store as O,billing_v11_store as B
    seed=Seed();counts={};start=time.monotonic()
    with acting(seed.state['users']['manager']):
        value=W.overview(COMPANY,DEPARTMENT,DAY,'day');overview_seconds=round(time.monotonic()-start,2)
        for key in ('patients','assessments','treatments','overdue','reviews','issues','ranking'):
            assert len(value[key])>=50,(key,len(value[key]),value['unavailable']);counts[key]=len(value[key])
        assert value['totals']['assessment_finished']>=120 and value['totals']['treatment_finished']==0
        assert len(value['trend'])==7 and value['trend'][-1]['date']==DAY
        assert value['workload_rule']=='V13-绩效归属-1' and value['ranking_snapshot']
        assert len({r['patient'] for r in value['patients']})==len(value['patients'])
        patients={r['patient']:r for r in value['patients']}
        for i in range(60):
            source=seed.state['sources'][str(i)]
            assert patients[source['patient']]['encounter']==source['encounter']
            for kind in ('physician','therapist'):
                user=seed.state['users'][kind+'-'+str(i)]
                row=next(row for row in value['ranking'] if row['name']==user);assert row['assessments']==1
                doc=frappe.get_doc('Rehab Assessment Task',seed.name('assessment-'+kind+'-completed-'+str(i)))
                assert doc.docstatus==1 and doc.status=='Completed' and doc.submitted_by==user and str(doc.submitted_at)[:10]==DAY
                assert not doc.signature_verified and doc.signature_status=='Not Connected' and doc.responses[0].score==i%2
            for kind,status in [('assigned','Assigned'),('in-progress','In Progress')]:
                doc=frappe.get_doc('Rehab Assessment Task',seed.name('assessment-'+kind+'-'+str(i)))
                assert doc.status==status and str(doc.due_date)==DAY and doc.assigned_to==seed.state['users']['physician-'+str(i)]
            doc=T.source('treatment',seed.name('treatment-'+str(i)))
            assert doc.status=='Scheduled' and str(doc.starts_at)[:10]==DAY and doc.equipment==seed.name('equipment-'+str(i))
            assert not frappe.db.exists('Rehab Treatment Execution',dict(treatment_task=doc.name))
            assert not frappe.db.exists(B.RECORD,dict(kind='Fee',source_name=doc.name))
            issue=T.device_issue(doc);assert issue and issue['work_order']==seed.name('work-order-'+str(i))
            work=frappe.get_doc(O.RECORD,issue['work_order']);assert work.kind=='WorkOrder' and work.status=='Open'
            hold=frappe.get_doc('Rehab Equipment Hold',issue['hold']);assert hold.status=='Open' and hold.resource==doc.equipment
            assert doc.name in frappe.parse_json(work.content_json)['affected']
            order=frappe.get_doc('Rehab Order',seed.name('review-'+str(i)))
            assert order.status=='Pending Review' and order.clinical_reviewer==seed.state['users']['reviewer'] and not order.signature_verified
        physicians=sum('康复医师' in row['roles'] for row in value['ranking']);therapists=sum('治疗师' in row['roles'] for row in value['ranking'])
        assert physicians>=60 and therapists>=60
    return dict(passed=True,site=frappe.local.site,dataset=DATASET,day=DAY,demonstration=True,counts=counts,
        physician_rank_cases=physicians,therapist_rank_cases=therapists,actual_assessment_submissions=120,
        overview_seconds=overview_seconds,total_validation_seconds=round(time.monotonic()-start,2),scheduled_not_started_treatments=60,new_treatment_executions=False,
        new_fees=False,forced_historical_dates=False,outbound_messages=False,read_only=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);args=parser.parse_args()
    frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.site=='rehab.myyr.top' else args.site)
    frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(verify(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
