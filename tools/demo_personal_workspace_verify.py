"""Read-only evidence for actual staff responsibility and completed work."""
import argparse,json
import frappe
from demo_personal_workspace_seed import Seed,COMPANY,DEPARTMENT,acting


def verify():
    from rehab import workbench_workspace_api as W,assessment_api as A
    seed=Seed();counts={};scope=dict(day=seed.day,company=COMPANY,department=DEPARTMENT)
    for actor,role,views in [('doctor','Rehab Physician',['tasks','ledger','patients','reminders','efficiency']),
            ('receiver','Rehab Physician',['tasks','patients','transfers']),('reviewer','Rehab Clinical Reviewer',['tasks','patients','reminders'])]:
        with acting(seed.state['users'][actor]):
            counts[actor]={}
            for view in views:
                value=W.queue(role,view=view,**scope);assert value['total']>=50 and len(value['rows'])==30,(actor,view,value['total'])
                counts[actor][view]=value['total']
            if actor=='doctor':
                metric=W.queue(role,view='efficiency',**scope)
                assert metric['personal']['assessments']>=60 and metric['rule']=='V13-绩效归属-1'
    with acting('Administrator'):
        for i in range(60):
            complete=A._read_task(seed.name('task-completed-'+str(i)))
            assert complete.docstatus==1 and complete.status=='Completed' and not complete.signature_verified
            assert complete.signature_status=='Not Connected' and '【演示】' in complete.conclusion
            assert complete.responses[0].score==i%2 and complete.responses[0].answered
            for kind,status,owner in [('pending','In Progress','doctor'),('transfer','Assigned','doctor'),('receiver','Assigned','receiver')]:
                doc=A._read_task(seed.name('task-'+kind+'-'+str(i)))
                assert doc.status==status and doc.assigned_to==seed.state['users'][owner] and str(doc.due_date)==seed.day
            doc=frappe.get_doc('Rehab Order',seed.name('review-'+str(i)))
            assert doc.status=='Pending Review' and doc.clinical_reviewer==seed.state['users']['reviewer'] and not doc.signature_verified
            old=frappe.get_doc(A.TASK,seed.original['patient-'+str(i)+'-personal-task']['name'])
            assert old.assigned_to=='Administrator' and old.status in ('Assigned','In Progress')
    return dict(passed=True,site=frappe.local.site,day=seed.day,demonstration=True,counts=counts,
        completed_software_assessments=60,pending_review_orders=60,core_assessment_tasks=240,pending_transfers=60,
        original_administrator_responsibility_preserved=True,workload_source='V13-绩效归属-1',zero_scores_preserved=True,
        hospital_ca_connected=False,outbound_messages=False,read_only=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);args=p.parse_args()
    frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.site=='rehab.myyr.top' else args.site);frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(verify(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
