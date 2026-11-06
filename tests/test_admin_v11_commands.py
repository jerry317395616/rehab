import importlib.util
import json
from datetime import datetime
from pathlib import Path
from types import ModuleType,SimpleNamespace
import unittest
from unittest.mock import patch

from rehab.admin_policy import validate_draft,validate_payload,validate_role_boundaries
from rehab.acupoint_review_rules import batch_digest


NOW=datetime(2026,11,6,12)

def load_commands():
    frappe=ModuleType('frappe');utils=ModuleType('frappe.utils')
    frappe.PermissionError=PermissionError
    class Config(dict):
        def __getattr__(self,key):return self.get(key)
    frappe.conf=Config(rehab_admin_restore_targets=[],db_name='test_rehab_adminv11_20261106',pause_scheduler=True,mute_emails=True)
    frappe.local=SimpleNamespace(site='test_rehab_adminv11_20261106')
    def throwing(message,exc=ValueError):raise exc(message)
    frappe.throw=throwing;frappe.session=SimpleNamespace(user='operator')
    frappe.as_json=lambda value:json.dumps(value,default=str)
    frappe.get_roles=lambda user:{'business':['Rehab Business Approver'],'it':['Rehab System Administrator']}.get(user,[])
    utils.get_datetime=lambda value:value if isinstance(value,datetime) else datetime.fromisoformat(value)
    utils.now_datetime=lambda:NOW
    spec=importlib.util.spec_from_file_location('_admin_v11_commands_test',Path(__file__).resolve().parents[1]/'rehab/admin_v11_commands.py')
    module=importlib.util.module_from_spec(spec)
    with patch.dict('sys.modules',{'frappe':frappe,'frappe.utils':utils}):spec.loader.exec_module(module)
    return module


class DraftValidationTests(unittest.TestCase):
    def test_free_text_cannot_publish_fake_scope_or_masking(self):
        data=dict(title='岗位',role_name='岗位',role_code='QA_ROLE',scope='业务用途说明',scope_mode='existing_native',matrix=[dict(doctype='Rehab Order',read=True,if_owner=True)])
        validate_payload('role_profile',data)
        for key in ('grant_scope','team','cross_department','sensitive_fields','field_scope','output_scope','print_scope'):
            with self.subTest(key=key):
                validate_draft('role_profile',{**data,key:'拟议范围'})
                with self.assertRaises(ValueError):validate_payload('role_profile',{**data,key:'拟议范围'})

    def test_partial_steps_are_not_ready_to_submit(self):
        for kind in ('qualification','role_profile','rule','release','dictionary','export_permission'):
            validate_draft(kind,{'title':'草稿'})
            with self.assertRaises(ValueError):validate_payload(kind,{'title':'草稿'})

    def test_partial_drafts_still_reject_invalid_permissions(self):
        with self.assertRaises(ValueError):validate_draft('role_profile',{'title':'草稿','matrix':[{'doctype':'Rehab Order','read':'false'}]})
        with self.assertRaises(ValueError):validate_draft('rule',{'title':'草稿','configuration':{'bypass_signature':True}})
        with self.assertRaises(ValueError):validate_draft('identity',{'title':'草稿','staff':{'like':'%'}})

    def test_native_field_levels_do_not_fake_owner_or_output_scopes(self):
        base=dict(title='岗位',role_name='岗位',role_code='QA_LEVEL',scope='实际层级')
        validate_payload('role_profile',{**base,'matrix':[dict(doctype='Rehab Treatment Task',read=True),dict(doctype='Rehab Treatment Task',permlevel=1,read=True)]})
        for row in (dict(permlevel='1'),dict(permlevel=True),dict(permlevel=10),dict(permlevel=1,if_owner=True),dict(permlevel=1,print=True),dict(permlevel=1,export=True)):
            with self.subTest(row=row),self.assertRaises(ValueError):validate_payload('role_profile',{**base,'matrix':[dict(doctype='Rehab Treatment Task',read=True,**row)]})
        with self.assertRaises(ValueError):validate_payload('role_profile',{**base,'matrix':[dict(doctype='Rehab Treatment Task',permlevel=1,read=True)]*2})

    def test_dictionary_amendments_require_source_version(self):
        data=dict(title='修订',target_doctype='Therapy Type',code='PT',label='项目',authority='Local',operation='Update')
        validate_draft('dictionary',data)
        with self.assertRaises(ValueError):validate_payload('dictionary',data)
        validate_payload('dictionary',{**data,'target_name':'PT','expected_source_version':'2026-11-06 12:00:00','reason':'校正'})

    def test_location_review_preserves_empty_legacy_digest(self):
        original={'name':'A','source_version':'V1'}
        self.assertEqual(batch_digest([original]),batch_digest([{**original,'location':''}]))
        self.assertNotEqual(batch_digest([original]),batch_digest([{**original,'location':'经核实的专业定位'}]))
        self.assertNotEqual(batch_digest([{**original,'location':'甲'}]),batch_digest([{**original,'location':'乙'}]))


class ExecutionEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.C=load_commands()
        self.actor=dict(user='operator',admin=False,roles={'Rehab Operations Engineer'})
        self.data=dict(app_version='commit-a',window_start='2026-11-06 10:00:00',window_end='2026-11-06 11:59:59',environment='rehab.myyr.top')
        self.doc=SimpleNamespace(kind='release',module_code='07',status='In Progress',created_by='author',assigned_to='operator',result_json=json.dumps({'plan_approvals':{'business':{'actor':'business','at':'2026-11-06 10:30:00'},'it':{'actor':'it','at':'2026-11-06 10:40:00'}}}))
        self.extra=dict(reason='实际执行记录',evidence_reference='REPORT-1',execution_id='DEPLOY-1',environment='rehab.myyr.top',started_at='2026-11-06 11:00:00',finished_at='2026-11-06 11:10:00',outcome='Succeeded',backup_reference='BACKUP-1',backup_verified_at='2026-11-06 10:55:00',deployed_version='commit-a')
        self.proof=patch.object(self.C,'proof',lambda doc,extra:dict(actor=self.C.frappe.session.user,at=str(NOW),reason=extra['reason'],evidence_reference=extra['evidence_reference']))
        self.proof.start();self.addCleanup(self.proof.stop)
        claim=patch.object(self.C,'claim_execution',lambda *args:None);claim.start();self.addCleanup(claim.stop)

    def record(self,**extra):return self.C.handle(self.doc,'record_execution',self.data,{**self.extra,**extra},self.actor)

    def test_execution_is_evidence_registration_not_automatic_deploy(self):
        result=self.record(actor='forged')
        self.assertEqual(result['status'],'Pending Verification')
        execution=result['result']['execution']
        self.assertEqual(execution['actor'],'operator')
        self.assertFalse(execution['automatically_executed'])

    def test_future_or_wrong_window_and_late_backup_fail(self):
        for fields in [dict(finished_at='2026-11-06 13:00:00'),dict(started_at='2026-11-06 09:00:00'),dict(backup_verified_at='2026-11-06 11:01:00')]:
            with self.subTest(fields=fields),self.assertRaises(ValueError):self.record(**fields)

    def test_actual_environment_and_version_must_match_approval(self):
        for fields in [dict(environment='child.example'),dict(deployed_version='unapproved')]:
            with self.subTest(fields=fields),self.assertRaises(ValueError):self.record(**fields)

    def test_named_executor_cannot_be_impersonated(self):
        self.actor['user']='other'
        with self.assertRaises(PermissionError):self.record()

    def test_effective_dual_approval_is_required(self):
        self.doc.result_json='{}'
        with self.assertRaises(ValueError):self.record()

    def test_old_generic_paths_cannot_fabricate_release_or_restore_success(self):
        for kind in ('release','restore_drill'):
            self.doc.kind=kind
            for action in ('feedback','verify'):
                with self.assertRaises(ValueError):self.C.validate_action(self.doc,action,{},self.extra,self.actor)

    def verification(self,passed=True):
        record=self.record();self.doc.result_json=json.dumps(record['result']);self.doc.status='Pending Verification'
        self.actor=dict(user='reviewer',admin=False,roles={'Rehab Business Approver'});self.C.frappe.session.user='reviewer'
        checks=[dict(key=key,passed=passed,evidence='已核对'+key) for key in ('version','login','business','evidence','new_business')]
        return self.C.handle(self.doc,'verify_execution',self.data,{**self.extra,'checks':checks},self.actor)

    def test_independent_success_and_failure_results_are_retained(self):
        result=self.verification(False)
        self.assertEqual(result['status'],'In Progress')
        self.assertFalse(result['result']['execution_verifications'][0]['passed'])

    def test_independent_complete_verification(self):
        self.assertEqual(self.verification(True)['status'],'Completed')

    def test_executor_cannot_close_own_execution(self):
        record=self.record();self.doc.result_json=json.dumps(record['result']);self.doc.status='Pending Verification'
        self.actor['admin']=True
        with self.assertRaises(PermissionError):self.C.handle(self.doc,'verify_execution',self.data,self.extra,self.actor)

    def test_failed_or_unknown_execution_cannot_be_verified_success(self):
        record=self.record(outcome='Unknown');self.doc.result_json=json.dumps(record['result']);self.doc.status='Pending Verification'
        self.actor=dict(user='reviewer',admin=True,roles=set())
        checks=[dict(key=key,passed=True,evidence='证据') for key in ('version','login','business','evidence','new_business')]
        with self.assertRaises(ValueError):self.C.handle(self.doc,'verify_execution',self.data,{**self.extra,'checks':checks},self.actor)

    def test_rollback_requires_original_execution_and_preserved_new_business(self):
        with self.assertRaises(ValueError):self.C.handle(self.doc,'record_rollback',self.data,self.extra,self.actor)
        record=self.record();self.doc.result_json=json.dumps(record['result'])
        with self.assertRaises(ValueError):self.C.handle(self.doc,'record_rollback',self.data,self.extra,self.actor)
        done=self.C.handle(self.doc,'record_rollback',self.data,{**self.extra,'preserves_new_business':True,'new_business_evidence':'MANIFEST'},self.actor)
        self.assertIn('execution',done['result']);self.assertIn('rollback_execution',done['result'])

    def test_restore_cannot_claim_a_production_target_is_isolated(self):
        self.doc.kind='restore_drill';self.data={'isolated_target':'test_rehab_only'}
        with self.assertRaises(ValueError):self.record(isolated_confirmed=True)

    def test_failed_security_retest_is_stored_and_not_closed(self):
        self.doc.kind='security_issue';self.doc.status='Pending Verification';self.actor=dict(user='reviewer',admin=False,roles={'Rehab Security Reviewer'})
        self.C.frappe.session.user='reviewer'
        checks=[dict(key=key,passed=(key!='expiry'),evidence='实际复测') for key in ('access','output','expiry','revocation')]
        result=self.C.handle(self.doc,'record_retest',{},dict(reason='到期复测失败',evidence_reference='PDF',checks=checks),self.actor)
        self.assertEqual(result['status'],'In Progress');self.assertEqual(len(result['result']['retest_history']),1)

    def test_legacy_verify_cannot_replace_the_required_four_scenarios(self):
        self.doc.kind='security_issue'
        checks=[dict(key='invented-'+str(n),passed=True,evidence='not the required scenario') for n in range(4)]
        with self.assertRaises(ValueError):self.C.validate_action(self.doc,'verify',{},dict(checks=checks),self.actor)

    def test_staff_change_cannot_apply_early_or_before_real_handoff_clears(self):
        self.actor['admin']=True
        source=SimpleNamespace(name='HP-1',modified='v1');account=SimpleNamespace(modified='u1')
        self.doc.result_json=json.dumps(dict(staff_handoff=dict(staff='HP-1'),staff_change_impact=dict(source_name='HP-1',source_version='v1',user_version='u1')))
        data=dict(staff='HP-1',valid_from='2026-11-06 13:00:00')
        with self.assertRaises(ValueError):self.C.assert_staff_change_ready(self.doc,data,self.actor)
        data['valid_from']='2026-11-06 11:00:00';self.doc.company='Company'
        with patch.object(self.C,'staff_change_source',return_value=(source,account)):
            for state in (dict(other_scope_pending=True,has_unsettled=True),dict(other_scope_pending=False,has_unsettled=True)):
                with patch.object(self.C,'staff_change_impact',return_value=state),self.assertRaises(ValueError):self.C.assert_staff_change_ready(self.doc,data,self.actor)


if __name__=='__main__':unittest.main()
