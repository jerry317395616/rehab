"""Validate persisted teaching sources through their live, permission-aware APIs."""
import argparse,json
from pathlib import Path

import frappe
from frappe.utils import nowdate

parser=argparse.ArgumentParser()
parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
args=parser.parse_args()
frappe.init(args.site);frappe.connect()
try:
    from rehab import specialty_v14_api as V,operations_v13_api as O,patient_home_api as H,assistant_api as A
    from rehab import assessment_profile_api as P,knowledge_api as K,protocol_api as T
    from rehab.assessment_api import _visible_link
    frappe.set_user('Administrator')
    company='【演示】康复业务中心'
    manifest=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+args.site+'.json').read_text())['objects']
    specialty={menu:V.queue(menu,dict(company=company))['total'] for menu in ('01','02','03','04','05','06')}
    assert all(total>=50 for total in specialty.values()),specialty
    workload=O.preview('09/02','workload',company,data=dict(start=nowdate(),end=nowdate()))
    assert len(workload['summaries'])>=60
    for row in workload['summaries']:
        expected=frappe.db.get_value('User',row['name'],'full_name') or '工作人员姓名未登记'
        assert row['staff']==expected
    actor=manifest['teaching-actor-59']['name'];label=frappe.db.get_value('User',actor,'full_name')
    selected=O.preview('09/02','workload',company,data=dict(start=nowdate(),end=nowdate(),search=label))
    assert len(selected['summaries'])==1 and selected['summaries'][0]['name']==actor
    from rehab.operations_v13_metrics import workload as period_source
    assert len(period_source(company,'',dict(start=nowdate(),end=nowdate(),search=label))['summaries'])==len(workload['summaries'])
    project=frappe.get_doc('Rehab Discipline Project',manifest['operations-project-59']['name'])
    matched=O.queue('09/04',company,search=project.title)
    assert len(matched['rows'])==1 and matched['rows'][0]['name']==project.name
    for section in ('09/01','10/02','10/03'):
        first=O.queue(section,company,page=1);third=O.queue(section,company,page=3)
        assert first['total']>=50 and third['rows']
        assert not {row['name'] for row in first['rows']}.intersection(row['name'] for row in third['rows'])
    def count_pages(fn,key):
        count=0;page=1
        while True:
            value=fn(page);count+=len(value[key])
            if not value.get('has_more'):return count
            page+=1
            assert page<=100
    counts=dict(profiles=count_pages(lambda page:P.get_profiles(page_number=page),'profiles'),
        knowledge=count_pages(lambda page:K.get_catalog(company=company,status='',page=page),'articles'),
        protocols=count_pages(lambda page:T.get_catalog(company=company,page=page),'protocols'),
        assistant=count_pages(lambda page:A.get_sessions(company,page_number=page),'sessions'))
    assert all(count>=60 for count in counts.values()),counts
    home_page=H.queue(company=company)
    assert home_page['total']>=60 and len(home_page['rows'])==20
    third_home=H.queue(company=company,page=3)
    assert third_home['rows'] and not {r['name'] for r in home_page['rows']}.intersection(r['name'] for r in third_home['rows'])
    precise=H.queue(company=company,search=frappe.db.get_value(H.PLAN,manifest['patient-59-home-plan']['name'],'title'))
    assert precise['total']==1 and precise['rows'][0]['name']==manifest['patient-59-home-plan']['name']
    education=count_pages(lambda page:K.get_catalog(company=company,audience='Education',status='',page=page),'articles')
    assert education>=60
    sources=[]
    for index in range(60):
        home=H.get_plan(manifest[f'patient-{index}-home-plan']['name'])
        assert home['plan']['status']=='Draft' and home['can_edit']
        account=manifest[f'teaching-actor-{index}']['name']
        assert frappe.db.get_value('User',account,'enabled')
        assert frappe.db.exists('User Permission',dict(user=account,allow='Company',for_value=company))
        for domain in ('TCM','PT','Speech','VR'):
            order=frappe.get_doc('Rehab Order',manifest[f'specialty-{domain}-{index}-order']['name'])
            task=manifest[f'specialty-{domain}-{index}-task']['name']
            assert order.status=='Awaiting Signature' and not order.signature_verified
            assert not frappe.db.exists('Rehab Treatment Execution',dict(treatment_task=task))
            sources.append(task)
    actor=manifest['teaching-actor-0']['name'];patient=manifest['patient-0']['name']
    frappe.set_user(actor)
    visible={menu:V.queue(menu,dict(company=company)) for menu in ('01','02','03','05')}
    assert all(result['total']>=1 and all(row['patient']==patient for row in result['rows']) for result in visible.values())
    assert not _visible_link('Company','【演示】V11系统管理演练机构')
    assert not _visible_link('Patient',manifest['patient-1']['name'])
    homes=H.queue(company=company)
    assert homes['total']==1 and homes['rows'][0]['patient']==patient
    try:H.queue(company='【演示】V11系统管理演练机构')
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Home directory accepted a foreign company')
    for menu,domain in (('01','TCM'),('02','PT'),('03','Speech'),('05','VR')):
        detail=V.task_detail(menu,manifest[f'specialty-{domain}-0-task']['name'],episode=manifest['patient-0-episode']['name'])
        assert detail['scope']['patient']==patient
    try:A.get_session(manifest['patient-0-assistant-session']['name'])
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Another actor read a private assistant session')
    frappe.set_user('Guest')
    try:H.queue(company=company)
    except (frappe.AuthenticationError,frappe.PermissionError):frappe.clear_messages()
    else:raise AssertionError('Guest read home training directory')
    try:V.queue('01',dict(company=company))
    except (frappe.AuthenticationError,frappe.PermissionError):frappe.clear_messages()
    else:raise AssertionError('Guest read clinical task rows')
    print(json.dumps(dict(passed=True,specialty=specialty,workload_staff=len(workload['summaries']),libraries=counts,
        unsigned_planned_tasks=len(sources),no_fabricated_executions=True,home_drafts=60,actor_scope_verified=True,
        private_sessions_protected=True,guest_blocked=True,home_directory_total=home_page['total'],education_drafts=education),ensure_ascii=False))
finally:
    frappe.db.rollback();frappe.destroy()
