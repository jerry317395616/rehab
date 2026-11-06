"""Real Frappe acceptance for V11 04/05, restricted to the isolated QA site."""
import json
import uuid
import hashlib
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from pathlib import Path
import frappe,rehab
from frappe.utils import now_datetime,add_to_date,today

SITE='test_rehab_adminv11_20261106'
BASE=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
PREFIX='QA-V11-INTEGRATIONS-'


def main():
    assert Path(rehab.__file__).resolve().is_relative_to(BASE/'admin-v11-candidate')
    frappe.init(SITE);frappe.connect();frappe.set_user('Administrator')
    results=[]
    try:
        assert frappe.conf.db_name==SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
        fixture=json.loads((BASE/'admin-v11-fixture.json').read_text());nonce=uuid.uuid4().hex[:8]
        clinician='qa_v11_integration_doctor_'+nonce+'@example.invalid'
        frappe.get_doc(dict(doctype='User',email=clinician,first_name='【演示】V11集成专业审核员',enabled=1,user_type='System User',send_welcome_email=0,roles=[dict(role=role) for role in ('Rehab Clinical Reviewer','Rehab Physician','Rehab Manager','Healthcare Administrator')])).insert(ignore_permissions=True)
        frappe.db.commit();fixture['users']['doctor']={'user':clinician}
        from rehab import admin_api as A,admin_v11_api as W
        from rehab import admin_v11_integrations as I
        from rehab import admin_runtime as R
        from rehab.admin_policy import RECORD
        company=fixture['company'];department=fixture['department'];doctor=fixture['users']['doctor']['user']
        def user(key):
            frappe.set_user(fixture['users'][key]['user']);frappe.local.session.data.csrf_token='isolated-integration-qa'
        def yes(label):results.append(label);print('PASS '+label,flush=True)
        def reject(fn,label):
            try:fn()
            except (frappe.PermissionError,frappe.ValidationError):yes(label);return
            raise AssertionError('Expected rejection: '+label)
        def save(module,kind,data):
            value=A.command(module,kind,'save',str(uuid.uuid4()),data=dict(title=PREFIX+nonce+'-'+kind,company=company,department=department,**data));frappe.db.commit();return value
        def act(value,action,extra=None,data=None):
            reply=A.command(value['result']['module'],value['result']['kind'],action,str(uuid.uuid4()),name=value['name'],expected_version=value['version'],extra=extra or {},data=data or {});frappe.db.commit();return reply
        def rule(domain,cfg,cases):
            user('admin');value=save('04','rule',dict(domain=domain,configuration=cfg,test_cases=cases,reviewer=doctor))
            value=act(value,'simulate');assert value['result']['result']['simulation_passed']
            value=act(value,'submit');user('doctor');value=act(value,'approve',dict(reason='【演示】核验本版专业门禁',confirmed=True));user('admin');return act(value,'activate')
        user('admin')
        initial=save('04','rule',dict(domain='排程',configuration={'window_days':2,'page_size':35},test_cases=[{'name':'远期日期仅影响展示','input':{'days_from_today':60},'expected':'Allow'}],reviewer=doctor))
        reject(lambda:act(initial,'submit'),'unexecuted simulation cannot enter professional review')
        initial=act(initial,'simulate');initial=act(initial,'submit')
        reject(lambda:act(initial,'approve',dict(reason='【演示】本人越权批准')),'author cannot approve own professional rule')
        user('doctor');initial=act(initial,'approve',dict(reason='【演示】默认窗口不得硬限日期'));user('admin');initial=act(initial,'activate')
        assert R.schedule_defaults(company,department)['page_size']==35
        order=frappe._dict(company=company,clinical_department=department,patient='QA-NO-PATIENT',therapy_type=None)
        start=add_to_date(now_datetime(),days=60);R.assert_schedule(order,start,add_to_date(start,minutes=30))
        yes('published display window permits scheduling beyond default and exposes page size')
        if frappe.get_meta('Therapy Type').has_field('disabled'):
            therapy=frappe.db.get_value('Therapy Type',{'disabled':0},'name');assert therapy
            point='integration_disabled_'+nonce;frappe.db.savepoint(point)
            try:
                frappe.db.set_value('Therapy Type',therapy,'disabled',1,update_modified=False)
                closed=frappe._dict(company='QA-NO-RULE-COMPANY',clinical_department=None,patient='QA-NO-PATIENT',therapy_type=therapy)
                reject(lambda:R.assert_schedule(closed,start,add_to_date(start,minutes=30)),'disabled native therapy blocks scheduling even without administrative rules')
            finally:frappe.db.rollback(save_point=point)
            assert not frappe.db.get_value('Therapy Type',therapy,'disabled')
        projected=W.workspace('04','12-04-07',record=initial['name'],mode='records',company=company)
        assert all('name' in row and 'value' in row and 'result' in row for row in projected['datasets']['preview'])
        yes('published rule projects non-empty prototype-compatible columns')
        gate=rule('医嘱',{'approval_mode':'ClinicalAndCA','require_clinical_review':True,'require_verified_signature':True},[{'input':{'clinical_reviewed':True,'signature_valid':False},'expected':'Block'}])
        assert gate['result']['result']['activation']['provider_status']=='NotConfigured'
        from rehab.integrations import signature_provider_error
        assert signature_provider_error();yes('approved order configuration cannot fabricate CA or unlock treatment')
        message=rule('消息',{'event_type':'Rehab Alert','channels':['In App'],'recipient_mode':'Original','deduplicate':True,'unknown_result':'QueryFirst'},[{'input':{'same_business_key':True},'expected':'Block'},{'input':{'channel_timeout':True},'expected':'Review'}])
        alert=frappe._dict(company=company,department=department)
        assert R.message_channel_allowed(alert,'In App') and not R.message_channel_allowed(alert,'WeCom')
        yes('published message rule preserves original in-app event and restricts disabled channel')
        diagnosis=frappe.db.get_value('Diagnosis',{},'name');assert diagnosis
        content=dict(schema='rehab-screening-v1',title=PREFIX+'【演示】筛查-'+nonce,diagnoses=[diagnosis],diagnosis_mode='Any',age_min=None,age_max=None,admission_hours_max=None,vitals=[],vital_max_age_hours=None,risk='Review',region='Other',disease_group='【演示】集成核验',suggestion='【演示】仅隔离站点规则验证，不用于患者诊疗',reference='【演示】V11集成验收样例，非临床规则',review_due_on=str(add_to_date(today(),days=30))[:10],recipient='Administrator',automatic=False)
        as_of=str(now_datetime());cases=[{'input':{'facts':{'diagnoses':[diagnosis],'admitted_at':as_of},'as_of':as_of},'expected':'Allow'},{'input':{'facts':{},'as_of':as_of},'expected':'Review'}]
        screening=rule('筛查',{'screening_content':content},cases)
        linked=screening['result']['result']['native_rule'];native=frappe.get_doc('Rehab Screening Rule',linked['name'])
        assert native.status=='Published' and native.created_by==fixture['users']['admin']['user'] and native.reviewed_by==doctor
        yes('admin screening version publishes through actual author and independent native clinician')
        user('doctor');screening=act(screening,'revoke',dict(reason='【演示】撤回隔离核验规则'))
        assert frappe.db.get_value('Rehab Screening Rule',native.name,'status')=='Withdrawn';yes('native screening withdrawal follows the same linked version')
        user('admin');mapping=save('05','interface_mapping',dict(system='【演示】未接入HIS',business_type='患者主索引',authority='【演示】仅本地协议校验',source_reference='QA-PROTOCOL',mapping=[{'source':'mpi','target':'external_id','required':True}],test_cases=[{'input':{'mpi':'QA-001'},'expected':{'external_id':'QA-001'}}],reviewer=fixture['users']['reviewer']['user']))
        mapping=act(mapping,'test_mapping');assert mapping['result']['result']['mapping_test']['passed'];yes('mapping samples perform actual local field transformation')
        mapping=act(mapping,'save',data={'test_cases':[{'input':{},'expected':{'external_id':None}}]})
        reject(lambda:act(mapping,'submit'),'edited mapping invalidates previous passed run')
        mapping=act(mapping,'test_mapping');assert not mapping['result']['result']['mapping_test']['passed'];yes('missing required mapped field remains a failed case')
        migration=save('05','migration',dict(source_system='【演示】历史索引',scope='【演示】两次就诊分层核验',rollback_plan='保留原始索引，不写入生产',isolated_target='isolated-manifest-'+nonce,source_rows=[{'kind':'patient','source_id':'P'},{'kind':'encounter','source_id':'V1','patient_id':'P'},{'kind':'encounter','source_id':'V2','patient_id':'P'},{'kind':'episode','source_id':'E','patient_id':'P','encounter_id':'V1'},{'kind':'execution','source_id':'X','patient_id':'P','encounter_id':'V2','episode_id':'E'}]))
        migration=act(migration,'run_migration');validation=migration['result']['result']['migration_validation']
        assert not validation['index_passed'] and not validation['production_write'] and not validation['isolated_import_executed'];yes('different encounters cannot share an episode in migration validation')
        dataset=W.workspace('05','12-05-11',record=migration['name'],mode='records',company=company)['datasets']
        assert dataset['failed_checks'] and dataset['sources'][0].get('name')=='P';yes('migration failures and true source identifiers project into required views')
        reject(lambda:act(migration,'verify_migration'),'unverified migration cannot be confirmed as completed')
        # Technical transport completion is deliberately insufficient business evidence.
        log=frappe.get_doc(dict(doctype='Integration Request',integration_type='Remote',integration_request_service=PREFIX+nonce,status='Completed',data='{}')).insert(ignore_permissions=True)
        frappe.db.commit()
        result=I.native_command('integration_logs',log.name,str(log.modified),'query_receipt',{})
        assert result['provider_status']=='NotConfigured' and not result['business_verified'];yes('completed transport never becomes signed or charged business success')
        reject(lambda:I.native_command('integration_logs',log.name,str(log.modified),'retry',{}),'technical log cannot authorize compensation replay')
        reject(lambda:I.read_native('integration_logs',log.name,'stale'),'source version changes block carried-over retry context')
        view=W.workspace('05','12-05-04',native=log.name,source='integration_logs',mode='native')['datasets']
        assert all(row.get('request_id')==log.name and row.get('source_name')==log.name and row.get('business_type') for row in view['exchange_chain'])
        yes('exchange chain is bound to the exact source request and source version')
        scoped=A.list_records('05',mode='native',source='integration_logs',company=company)
        assert not scoped['rows'] and scoped.get('notice');yes('unscoped technical logs are not silently attributed to the selected hospital')
        reject(lambda:I.source_datasets('05','integration_logs',{'name':log.name,'modified':str(log.modified)},company,department),'changing institution scope rejects a carried-over original source')
        for source in ('clinical_operations','patient_operations','alert_deliveries','clinical_records','orders'):
            listing=A.list_records('05',mode='native',source=source,company=company)
            assert isinstance(listing['rows'],list)
            for row in listing['rows']:assert not {'patient_name','content_json','receipt_json','refs_json','provider_identity'}&set(row)
        yes('five native source lists preserve original authorization and exclude raw clinical payload')
        # Two independent real connections race different approved successor versions.
        old=rule('排程',{'max_per_day':1},[{'input':{'count':1},'expected':'Block'}])
        before=frappe.get_doc(RECORD,old['name']);frozen=(str(before.modified),before.data_json,before.result_json)
        candidates=[]
        for maximum in (2,3):
            user('admin');candidate=save('04','rule',dict(domain='排程',source_record=old['name'],source_version=old['version'],configuration={'max_per_day':maximum},test_cases=[{'input':{'count':1},'expected':'Allow'}],reviewer=doctor))
            candidate=act(candidate,'simulate');candidate=act(candidate,'submit');user('doctor');candidates.append(act(candidate,'approve',dict(reason='【演示】核验同源替代版本')))
        barrier=Barrier(2)
        def compete(index):
            frappe.init(SITE);frappe.connect();frappe.set_user(fixture['users']['admin' if index==0 else 'reviewer']['user'])
            frappe.local.session.data.csrf_token='isolated-integration-race'
            try:
                assert frappe.conf.db_name==SITE and frappe.conf.pause_scheduler
                candidate=candidates[index];barrier.wait(timeout=20)
                result=A.command('04','rule','activate',str(uuid.uuid4()),name=candidate['name'],expected_version=candidate['version'])
                frappe.db.commit();return dict(active=True,name=result['name'])
            except (frappe.ValidationError,frappe.PermissionError):frappe.db.rollback();return dict(active=False,name=candidates[index]['name'])
            finally:frappe.destroy()
        with ThreadPoolExecutor(max_workers=2) as pool:outcomes=list(pool.map(compete,(0,1)))
        assert sum(row['active'] for row in outcomes)==1;frappe.db.rollback();user('admin')
        yes('concurrent approved replacement branches produce exactly one active successor')
        successor=next(row['name'] for row in outcomes if row['active'])
        current=R.rules(company,department,'排程',now_datetime());ids={row.name for row,cfg in current}
        assert successor in ids and old['name'] not in ids;yes('current runtime uses approved successor without stacking old constraint')
        retained=frappe.get_doc(RECORD,old['name'])
        assert frozen==(str(retained.modified),retained.data_json,retained.result_json);yes('replacement leaves original record content version and evidence unchanged')
        state=I.rule_runtime_state(retained)
        assert state['runtime_status']=='已替代' and not state['runtime_active'] and state['superseded_by']==successor;yes('read-only rule projection identifies the actual active successor')
        future=add_to_date(now_datetime(),days=2);future_end=add_to_date(future,days=1)
        source=A.project(frappe.get_doc(RECORD,successor))
        pending=save('04','rule',dict(domain='排程',source_record=successor,source_version=source['version'],configuration={'max_per_day':4},test_cases=[{'input':{'count':3},'expected':'Allow'}],reviewer=doctor,valid_from=str(future),valid_to=str(future_end)))
        pending=act(pending,'simulate');pending=act(pending,'submit');user('doctor');pending=act(pending,'approve',dict(reason='【演示】核验未来版本生效边界'));user('admin');pending=act(pending,'activate')
        assert successor in {row.name for row,cfg in R.rules(company,department,'排程',now_datetime())}
        effective_ids={row.name for row,cfg in R.rules(company,department,'排程',add_to_date(future,minutes=1))}
        assert pending['name'] in effective_ids and successor not in effective_ids;yes('future replacement preserves old rules until the approved effective boundary')
        expired={row.name for row,cfg in R.rules(company,department,'排程',add_to_date(future_end,minutes=1))}
        assert not ({old['name'],successor,pending['name']}&expired);yes('expired successor cannot silently reactivate historical rule constraints')
        report=dict(status='PASS',site=SITE,count=len(results),checks=results,completed_at=str(now_datetime()),production_touched=False,external_request_sent=False,
            source_hashes={name:hashlib.sha256((BASE/'admin-v11-candidate'/name).read_bytes()).hexdigest() for name in ('rehab/admin_v11_integrations.py','rehab/admin_runtime.py','rehab/admin_v11_integration_rules.py','rehab/admin_sources.py','rehab/alert_delivery_api.py','rehab/treatment_v9_schedule.py','tools/admin_v11_integrations_qa.py')})
        (BASE/'admin-v11-integrations-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps(report,ensure_ascii=False),flush=True)
    finally:
        frappe.db.rollback();frappe.destroy()


if __name__=='__main__':main()
