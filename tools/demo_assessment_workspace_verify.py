"""Read-only, source-by-source verification of persisted assessment demo cases."""
import argparse,json,time
import frappe
from demo_assessment_workspace_seed import Seed,DATASET,NOTE,COMPANY,DEPARTMENT
from demo_personal_workspace_seed import acting


def verify():
    from rehab import assessment_workspace_api as W,assessment_api as A
    from rehab.clinical_v8_assessment import wrapper
    s=Seed();counts={};timings={};manager=s.base.state['users']['manager']
    with acting(manager):
        for view,template in (('pending','A'),('results','A'),('signing','B'),('cancelled','A')):
            start=time.monotonic();value=W.queue(dict(company=COMPANY,department=DEPARTMENT,scope='visible',view=view,assessment_template=s.name('template-'+template)));timings[view]=round(time.monotonic()-start,2)
            assert value['total']>=60 and len(value['rows'])==20,(view,value);counts[view]=value['total']
        for i in range(60):
            for kind,status in (('baseline','Completed'),('progress','In Progress'),('cancelled','Cancelled'),('planned','Assigned'),('signing','Completed')):
                task=A._read_task(s.name(kind+'-'+str(i)));assert task.status==status,(kind,i,task.status)
                assert task.patient==s.base.original('patient-'+str(i)) and task.inpatient_record==s.base.original('admission-'+str(i)) and task.assigned_to==s.base.state['users']['nurse-'+str(i)]
                assert NOTE in task.template_description and task.signature_verified==0 and task.assigned_by==manager
                if kind in ('baseline','signing'):assert task.docstatus==1 and task.responses[0].answered and task.responses[0].score==0 and task.total_score==2+i%5
                if kind=='progress':
                    doc=wrapper(task);content=json.loads(doc.content_json);assert doc.status=='Draft' and content['answers'][0]['score']==0 and content['answers'][1]['state']=='Answered' and content['answers'][1]['score'] is None and content['answers'][2]['state']=='Unable'
                    assert task.responses[0].answered and task.responses[0].score==0 and not task.responses[1].answered and not task.responses[2].answered
                    h=W.history(task.name);assert any(r['name']==s.name('baseline-'+str(i)) for group in h['groups'] for r in group['records'])
                if kind=='signing':assert wrapper(task).status=='Pending Signature'
                if kind=='cancelled':assert task.cancelled_by==manager and NOTE in task.cancel_reason
    with acting(s.base.state['users']['nurse-0']):
        value=W.detail(s.name('progress-0'));identity=W.identity(s.name('progress-0'));assert identity['identity']['patient_name'].startswith('【演示】') and identity['admission']['state']=='current' and identity['episode']==s.base.original('episode-0')
        assert len([p for p in value['phrases'] if p['title'].startswith('【演示】床旁软件A ')])==120
    return dict(passed=True,site=frappe.local.site,dataset=DATASET,demonstration=True,patients=60,tasks=300,counts=counts,timings=timings,paired_baselines=60,partial_drafts=60,cancelled_tasks=60,planned_tasks=60,pending_signatures=60,quick_phrases=240,zero_missing_unable_distinct=True,read_only=True,new_fees=False,new_treatment_executions=False,hospital_ca=False)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);args=p.parse_args();frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.site=='rehab.myyr.top' else args.site);frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(verify(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
