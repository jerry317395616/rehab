"""Check dated queues, visit layering and retained historical source records."""
import argparse
import json
from pathlib import Path
import frappe
from frappe.utils import nowdate,get_datetime,now_datetime

parser=argparse.ArgumentParser()
parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
args=parser.parse_args();frappe.init(args.site);frappe.connect()
try:
    from rehab import treatment_v9_api as T,specialty_v14_api as P,document_v10_api as D,operations_v13_api as O,workbench_v15_api as W
    frappe.set_user('Administrator');day=nowdate();company='【演示】康复业务中心'
    root=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+args.site+'.json').read_text())['objects']
    daily=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-daily-'+day+'-'+args.site+'.json').read_text())['objects']
    checked={};tasks=[]
    for index in range(60):
        key=f'patient-{index}';original=frappe.get_doc('Rehab Treatment Task',root[key+'-task']['name'])
        planned=frappe.get_doc('Rehab Treatment Task',daily[key+'-task']['name']);tasks.append(planned.name)
        assert original.name!=planned.name and str(original.starts_at)[:10]<day and str(planned.starts_at)[:10]==day
        assert planned.patient==original.patient and planned.company==company and planned.status=='Scheduled' and not planned.therapy_session
        assert planned.assigned_to==daily[f'teaching-actor-{index}']['name']
        before,after=root[key]['encounter'],daily[key]['encounter']
        if before.startswith('pe:'):
            assert before!=after and root[key+'-episode']['name']!=daily[key+'-episode']['name']
            assert str(frappe.db.get_value('Patient Encounter',before[3:],'encounter_date'))<day
            assert str(frappe.db.get_value('Patient Encounter',after[3:],'encounter_date'))==day
        else:
            assert before==after and root[key+'-episode']['name']==daily[key+'-episode']['name']
        score=frappe.get_doc('Rehab Assessment Task',daily[f'teaching-actor-{index}-assessment']['name'])
        assert score.status=='Completed' and str(score.assessed_at)[:10]==day and get_datetime(score.assessed_at)<=now_datetime()
        for domain in ('TCM','PT','Speech','VR'):
            task=frappe.get_doc('Rehab Treatment Task',daily[f'specialty-{domain}-{index}-task']['name']);tasks.append(task.name)
            assert str(task.starts_at)[:10]==day and task.status=='Scheduled' and not task.therapy_session
        cancelled=frappe.get_doc('Rehab Treatment Task',daily[f'cancellation-history-{index}-task']['name'])
        assert str(cancelled.starts_at)[:10]==day and cancelled.status=='Cancelled' and not cancelled.therapy_session
    assert len(set(tasks))==300
    assert not frappe.db.count('Rehab Treatment Execution',{'treatment_task':['in',tasks]})
    for menu in ('01','02','03','04','05','06'):
        value=T.queue(menu,dict(company=company,date=day),1);assert value['total']>=50,('04/'+menu,value['total'])
        checked['04/'+menu]=value['total']
    for menu in ('01','02','03','05'):
        value=P.queue(menu,dict(company=company,date=day),1);assert value['total']>=50
        checked['05/'+menu]=value['total']
    for menu in ('01','02'):
        value=D.queue(menu,dict(company=company,date=day),1);assert value['total']>=50,('07/'+menu,value['total'])
        checked['07/'+menu]=value['total']
    workload=O.preview('09/02','workload',company,data=dict(start=day,end=day))
    assert len(workload['summaries'])>=50;checked['09/02']=len(workload['summaries'])
    messages=W.inbox();assert len(messages)>=50;checked['01/03']=len(messages)
    print(json.dumps(dict(passed=True,business_date=day,current_queues=checked,scheduled_demo_tasks=300,
                          no_treatment_execution_fabricated=True,old_task_dates_preserved=True,
                          outpatient_visits_and_episodes_separate=True,inpatient_episode_preserved=True,
                          actual_software_assessment_submissions=60,actual_cancellations_without_treatment=60),ensure_ascii=False))
finally:frappe.db.rollback();frappe.destroy()
