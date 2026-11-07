"""Read-only verification of native discharge and unconsented teaching access."""
import argparse,json
from pathlib import Path
import frappe

parser=argparse.ArgumentParser()
parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
args=parser.parse_args();frappe.init(args.site);frappe.connect()
try:
    from rehab import followup_api as F,patient_portal_api as P,patient_v7_api as V
    from rehab.patient_portal_permissions import portal_account
    from rehab.treatment_workstation_api import get_tasks
    from rehab.treatment_v9_execution import all_tasks
    frappe.set_user('Administrator');company='【演示】康复业务中心'
    manifest=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+args.site+'.json').read_text())['objects']
    discharged=set()
    for index in range(60):
        key=f'discharged-patient-{index}'
        admission=frappe.get_doc('Inpatient Record',manifest[key+'-admission']['name'])
        assert admission.status=='Discharged' and admission.discharge_datetime
        discharged.add(admission.patient)
        plan=F.get_plan(manifest[key+'-followup']['name'])
        assert plan['plan']['status']=='Draft' and not plan['plan']['contact_allowed'] and plan['source_valid']
        grant=frappe.get_doc('Rehab Patient Access',manifest[f'patient-{index}-portal-access']['name'])
        assert grant.status=='Pending Consent' and not grant.consented_at
        assert portal_account(grant.portal_user)
        assert frappe.db.get_value('Patient',grant.patient,'user_id')==grant.portal_user
    board=F.get_board(company=company);assert board['total']>=60
    history=V.patients(mode='history',values=dict(company=company));assert history['total']>=60
    page=1
    while True:
        current=V.patients(values=dict(company=company),page=page)
        assert not discharged.intersection(row['patient'] for row in current['rows'])
        if not current.get('has_more'):break
        page+=1;assert page<100
    first=get_tasks(scope='visible');large=get_tasks(scope='visible',page_size=100)
    assert len(first['rows'])==20 and len(large['rows'])==100
    assert [r['name'] for r in first['rows']]==[r['name'] for r in large['rows'][:20]]
    tasks,_=all_tasks(dict(company=company,scope='visible'))
    assert len(tasks)>=300 and len(tasks)==len({row['name'] for row in tasks})
    user=manifest['patient-0-portal-user']['name'];grant=manifest['patient-0-portal-access']['name']
    frappe.set_user(user);own=P.get_portal()
    assert len(own['accesses'])==1 and own['accesses'][0]['name']==grant
    try:P.get_dashboard(grant)
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Pending consent allowed clinical data access')
    try:P.get_access(manifest['patient-1-portal-access']['name'])
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Patient read another access record')
    print(json.dumps(dict(passed=True,discharged_patients=60,followup_drafts=60,pending_consent=60,
        followup_total=board['total'],history_total=history['total'],discharged_excluded_from_current=True,
        unconsented_access_blocked=True,other_patient_blocked=True,task_pagination_compatible=True,
        authorized_task_rows=len(tasks)),ensure_ascii=False))
finally:
    frappe.db.rollback();frappe.destroy()
