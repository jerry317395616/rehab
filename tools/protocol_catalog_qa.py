"""Real protocol lifecycle, matching, paging and current-source access guards."""
import argparse,json
from pathlib import Path
from uuid import uuid4
import frappe

parser=argparse.ArgumentParser();parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
args=parser.parse_args();frappe.init(args.site);frappe.connect()
try:
    from rehab import protocol_api as P
    frappe.set_user('Administrator')
    company='【演示】康复业务中心'
    manifest=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+args.site+'.json').read_text())['objects']
    samples=[manifest[f'protocol-scenario-{i}'] for i in range(60)]
    pages=[P.get_catalog(company=company,search='【演示】全菜单业务样例评估结果匹配方案',page=i) for i in (1,2,3)]
    assert all(row['total']>=60 and len(row['protocols'])==20 for row in pages)
    assert len({row['name'] for page in pages for row in page['protocols']})==60
    for sample in samples:
        result=P.get_protocol(sample['name']);doc=result['protocol'];value=result['content']
        assert doc['status']=='Published' and doc['created_by']!=doc['reviewed_by'] and value['recommend_enabled'] and value['recommend_default']
        assert value['items'][0]['defaults']['gap_minutes']==5
        matched=P.get_recommendations(sample['source'],sample['category'],sample['impairment'])
        assert matched['default_protocol']==sample['name']
    patient=frappe.get_doc('Patient',manifest['patient-59']['name'])
    large_scope=False
    try:
        options=P.recommendation_sources(company=company)
        assert options['total']>=60 and len(options['rows'])==20
    except frappe.ValidationError as error:
        if '超过完整核验范围' not in str(error):raise
        frappe.clear_messages();large_scope=True
    named=P.recommendation_sources(company=company,search=patient.patient_name)
    assert named['rows'] and all(row['patient']==patient.name for row in named['rows'])
    # Write checks are deliberately rolled back, even on the formal site.
    frappe.db.savepoint('protocol_lifecycle_qa')
    sample=P.get_protocol(samples[0]['name']);value=sample['content'];value['title']='【演示】诊疗模板闭环自动核验临时版本'
    copy=P.create_protocol(company,value,uuid4().hex,copy_from=sample['protocol']['name'])
    row=copy['protocol'];assert row['version']>sample['protocol']['version'] and row['family']==sample['protocol']['family']
    value['description']+='【演示】编辑核验'
    edited=P.update_protocol(row['name'],str(row['modified']),value)
    try:P.update_protocol(row['name'],str(row['modified']),value)
    except frappe.ValidationError:frappe.clear_messages()
    else:raise AssertionError('Stale editor overwrote a new revision')
    pending=P.change_protocol(row['name'],str(edited['protocol']['modified']),'submit','【演示】真实接口送审核验',assigned_reviewer=sample['protocol']['reviewed_by'])
    try:P.change_protocol(row['name'],str(pending['protocol']['modified']),'publish','【演示】不能自行审核',clinical_confirmed=True,rights_confirmed=True)
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Author independently approved their own protocol')
    frappe.set_user(sample['protocol']['reviewed_by'])
    returned=P.change_protocol(row['name'],str(pending['protocol']['modified']),'return','【演示】退回供编辑复核')
    frappe.set_user('Administrator')
    deleted=P.change_protocol(row['name'],str(returned['protocol']['modified']),'delete','【演示】删除临时核验草稿并保留来源')
    assert deleted['protocol']['status']=='Deleted' and frappe.db.exists('Rehab Protocol',row['name'])
    assert not P.get_catalog(search=value['title'],company=company,include_deleted=False)['protocols']
    assert P.get_catalog(search=value['title'],company=company,status='Deleted')['protocols']
    history=P.get_history(row['name']);assert history['total']==5 and all(event['actor_name'] for event in history['events'])
    frappe.db.rollback(save_point='protocol_lifecycle_qa')
    assert not frappe.db.exists('Rehab Protocol',row['name'])
    # A scoped therapist can only choose their own actually readable patients.
    actor=manifest['teaching-actor-0']['name'];own=manifest['patient-0']['name']
    frappe.set_user(actor)
    scoped=P.recommendation_sources(company=company)
    assert scoped['rows'] and all(row['patient']==own for row in scoped['rows'])
    try:P.recommendation_sources(company='【演示】V11系统管理演练机构')
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Source selector accepted a foreign company')
    try:P.get_recommendations(samples[1]['source'],samples[1]['category'],samples[1]['impairment'])
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Source matching bypassed patient permissions')
    frappe.set_user('Guest')
    try:P.get_catalog(company=company)
    except (frappe.PermissionError,frappe.AuthenticationError):frappe.clear_messages()
    else:raise AssertionError('Guest read protocol library')
    print(json.dumps(dict(passed=True,independently_reviewed_demo_scenarios=60,paging_verified=True,
        name_search_verified=True,lifecycle_rolled_back=True,stale_version_blocked=True,author_self_review_blocked=True,
        retained_delete_verified=True,foreign_patient_blocked=True,guest_blocked=True,large_scope_requires_search=large_scope),ensure_ascii=False))
finally:
    frappe.db.rollback();frappe.destroy()
