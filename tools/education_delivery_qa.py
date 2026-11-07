"""Native persisted assignment lifecycle, current source scope and no staff consent."""
import argparse,json
from pathlib import Path
from uuid import uuid4
import frappe
parser=argparse.ArgumentParser();parser.add_argument('--site',choices=['test_rehab_adminv11_20261106','rehab.myyr.top'],required=True)
args=parser.parse_args();frappe.init(args.site);frappe.connect()
try:
    from rehab import education_api as E,knowledge_api as K
    from rehab.education_rules import ASSIGNMENT,CONSENT
    manifest=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+args.site+'.json').read_text())['objects'];frappe.set_user('Administrator')
    company='【演示】康复业务中心'
    options=E.get_options();assert options['can_create'] and options['companies'] and options['recipients']==[]
    directory=E.get_options(company=company,search='宣教闭环专用患者');assert directory['total']==2 and len(directory['recipients'])==2
    articles=E.get_articles(company=company,category='【演示】患者端操作教学');assert articles['total']>=60 and all(row['category']=='【演示】患者端操作教学' for row in articles['articles'])
    pages=[E.get_queue(company=company,page=page) for page in (1,2,3)]
    assert all(page['total']>=60 and len(page['rows'])==20 for page in pages)
    assert len({row['name'] for page in pages for row in page['rows']})==60
    for index in range(60):
        value=E.get_assignment(manifest[f'education-assignment-{index}']['name'])
        assert value['record']['status']=='Draft' and value['can_edit'] and not value['can_send'] and value['send_reason']
        article=K.get_article(manifest[f'education-reviewed-{index}']['name'])
        assert article['article']['status']=='Published' and article['article']['created_by']!=article['article']['reviewed_by']
        assert article['article']['public_access']==0 and len(article['media'])==2
    example=E.get_assignment(manifest['education-assignment-0']['name'])['record']
    try:E.change_assignment(example['name'],str(example['modified']),'send','【演示】未同意不得发送',True)
    except (frappe.PermissionError,frappe.ValidationError):frappe.db.rollback();frappe.clear_messages()
    else:raise AssertionError('Pending patient was sent education')
    assert not frappe.db.get_value(ASSIGNMENT,example['name'],'sent_at')
    try:E.enroll(manifest['education-portal-access']['name'],E.digest(E.POLICY),True)
    except frappe.PermissionError:frappe.db.rollback();frappe.clear_messages()
    else:raise AssertionError('Staff forged a patient enrollment')
    # Dedicated temporary draft only; all changes use the native APIs and remain in history.
    value=E.create_assignment(manifest['education-portal-access']['name'],example['article'],'【演示】临时闭环核验，尚未发送。',uuid4().hex);frappe.db.commit()
    record=value['record'];name=record['name'];assert value['can_edit'] and record['status']=='Draft' and not record['sent_at']
    changed=E.update_assignment(name,str(record['modified']),record['article'],'【演示】实际修改说明，并保留原发送草稿。');frappe.db.commit()
    try:E.update_assignment(name,str(record['modified']),record['article'],'【演示】过期编辑不得覆盖')
    except frappe.ValidationError:frappe.db.rollback();frappe.clear_messages()
    else:raise AssertionError('Stale draft overwrote current content')
    doc=frappe.get_doc(ASSIGNMENT,name);doc.staff_note='【演示】不得绕过工作台改写'
    try:doc.save(ignore_permissions=True)
    except frappe.PermissionError:frappe.db.rollback();frappe.clear_messages()
    else:raise AssertionError('Generic document save bypassed lifecycle')
    deleted=E.change_assignment(name,str(changed['record']['modified']),'delete','【演示】结束临时核验，保留全部操作历史。');frappe.db.commit()
    assert deleted['record']['status']=='Deleted' and E.get_history(name)['total']==3
    assert frappe.db.exists(ASSIGNMENT,name)
    frappe.set_user(manifest['teaching-actor-0']['name'])
    own=E.get_queue(company=company);assert own['rows'] and all(row['patient']==manifest['patient-0']['name'] for row in own['rows'])
    try:E.get_assignment(manifest['education-assignment-1']['name'])
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Foreign patient education visible')
    frappe.set_user(manifest['patient-1-portal-user']['name'])
    try:E.open_patient_assignment(example['name'])
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Another portal user read a staff assignment')
    frappe.set_user('Guest')
    try:E.get_queue(company=company)
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Guest read education queue')
    print(json.dumps(dict(passed=True,reviewed_demo_articles=60,unsent_patient_drafts=60,pages_verified=True,pending_consent_blocks_send=True,
        staff_cannot_enroll=True,real_crud_and_retained_delete=True,stale_edit_blocked=True,generic_save_blocked=True,foreign_patient_blocked=True,guest_blocked=True)))
finally:frappe.db.rollback();frappe.destroy()
