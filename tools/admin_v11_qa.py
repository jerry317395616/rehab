"""Isolated real-Frappe V11 administration acceptance. Never run on production.

Creates only synthetic marked records and private test identities in the dedicated
site. It registers simulated QA execution evidence; it never deploys or restores.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
from io import BytesIO
from types import SimpleNamespace
import uuid
from unittest.mock import patch

import frappe,rehab
from frappe.utils import add_to_date,now_datetime,today

SITE='test_rehab_adminv11_20261106'
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
CANDIDATE=O/'admin-v11-candidate'
PREFIX='QA-V11-ADMIN-20261106-'
checks=[]

def yes(name):checks.append(name);print('PASS '+name,flush=True)

def reject(fn,label):
    try:fn()
    except (frappe.ValidationError,frappe.PermissionError,frappe.AuthenticationError):yes(label);return
    raise AssertionError('Expected denial: '+label)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--setup-only',action='store_true');args=parser.parse_args()
    assert Path(rehab.__file__).resolve().is_relative_to(CANDIDATE)
    frappe.init(SITE);frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.conf.db_name==SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
        frappe.reload_doc('rehab','doctype','rehab_acupoint',force=True)
        from frappe.installer import update_site_config
        update_site_config('rehab_admin_restore_targets',[SITE]);frappe.conf.rehab_admin_restore_targets=[SITE]
        from rehab import admin_api as A
        from rehab.admin_policy import RECORD,canonical,controlled
        from rehab.admin_install import setup
        setup()
        fixture_path=O/'admin-v11-fixture.json'
        f=json.loads(fixture_path.read_text()) if fixture_path.exists() else dict(prefix=PREFIX,users={})
        assert f['prefix']==PREFIX
        cases={
            'admin':('系统管理人员',['System Manager','Rehab System Administrator','Rehab Manager','Healthcare Administrator']),
            'reviewer':('独立管理审核员',['System Manager','Rehab Manager']),
            'doctor':('临床专业审核医师',['Rehab Clinical Reviewer','Rehab Physician','Rehab Manager']),
            'security':('独立安全复核员',['Rehab Security Reviewer','Rehab Manager']),
            'business':('业务审批人员',['Rehab Business Approver','Rehab Manager']),
            'ops':('运维执行责任人',['Rehab Operations Engineer']),
            'ordinary':('普通治疗师',['Rehab Therapist']),
            'responsible':('安全整改责任人',['Rehab Security Responsible']),
        }
        for key,(label,roles) in cases.items():
            email=f'qa_admin_v11_20261106_{key}@example.invalid'
            password=f['users'].get(key,{}).get('password') or secrets.token_urlsafe(30)
            created=not frappe.db.exists('User',email)
            if created:
                assert all(frappe.db.exists('Role',role) for role in roles)
                frappe.get_doc(dict(doctype='User',email=email,first_name='【演示】'+label,enabled=1,user_type='System User',send_welcome_email=0,roles=[dict(role=role) for role in roles])).insert(ignore_permissions=True)
            else:
                assert frappe.db.get_value('User',email,'first_name')=='【演示】'+label
                account=frappe.get_doc('User',email)
                original_roles={r.role for r in account.roles}
                if key=='admin':account.set('roles',[r for r in account.roles if r.role!='Physician'])
                for role in roles:
                    if role not in {r.role for r in account.roles}:account.append('roles',dict(role=role))
                if original_roles!={r.role for r in account.roles}:account.save(ignore_permissions=True)
            from frappe.utils.password import update_password
            if args.setup_only or created:update_password(email,password,logout_all_sessions=True)
            f['users'][key]=dict(user=email,password=password,label='【演示】'+label)
        f['company']=frappe.db.get_value('Company',{},'name');assert f['company'],'QA needs restored hospital master data'
        f['department']=frappe.db.get_value('Medical Department',{},'name');assert f['department']
        os.umask(0o077);fixture_path.write_text(json.dumps(f,ensure_ascii=False));fixture_path.chmod(0o600)
        frappe.db.commit();frappe.clear_cache()
        if args.setup_only:print('ADMIN_V11_ISOLATED_FIXTURE_READY',flush=True);return
        nonce=uuid.uuid4().hex[:7]
        def user(key):frappe.set_user(f['users'][key]['user']);frappe.local.session.data.csrf_token='isolated-admin-v11-test'
        def save(module,kind,data):
            value=A.command(module,kind,'save',str(uuid.uuid4()),data={'title':PREFIX+kind+'-'+nonce,'company':f['company'],**data});frappe.db.commit();return value
        def act(record,action,extra=None,**kwargs):
            value=A.command(record['result']['module'],record['result']['kind'],action,str(uuid.uuid4()),name=record['name'],expected_version=record['version'],extra=extra or {},**kwargs);frappe.db.commit();return value
        def approved(module,kind,data,reviewer='reviewer'):
            user('admin');value=save(module,kind,{'reviewer':f['users'][reviewer]['user'],**data})
            value=act(value,'submit');user(reviewer);value=act(value,'approve',{'reason':'【演示】独立核验当前版本'});return value
        def attach(record,label='evidence',content=None):
            from reportlab.pdfgen import canvas
            from werkzeug.datastructures import FileStorage
            from rehab.admin_evidence import upload
            buffer=BytesIO();pdf=canvas.Canvas(buffer);pdf.drawString(45,760,'V11 ISOLATED QA - SYNTHETIC EVIDENCE - NOT CLINICAL / NOT A REAL DEPLOYMENT');pdf.drawString(45,730,label);pdf.save()
            source=FileStorage(stream=BytesIO(buffer.getvalue() if content is None else content),filename=PREFIX+label+'.pdf',content_type='application/pdf')
            request=SimpleNamespace(files={'file':source})
            with patch.object(frappe,'request',request):value=upload(record['result']['module'],record['name'],record['version'],str(uuid.uuid4()))
            frappe.db.commit();return value
        user('admin')
        assert 'Physician' not in frappe.get_roles() and frappe.has_permission('Healthcare Practitioner','create') and frappe.has_permission('Healthcare Practitioner','write');yes('technical identity maintenance does not grant a clinical physician role')
        for module in ('01','02','03','06','07'):
            assert isinstance(A.list_records(module)['rows'],list);yes('native management source '+module)
        partial=save('02','role_profile',{})
        reject(lambda:act(partial,'submit'),'partial role draft cannot be submitted')
        partial=act(partial,'save',data={'role_name':PREFIX+'role-'+nonce})
        assert partial['result']['data']['title'].startswith(PREFIX);yes('multi-step draft preserves previous fields')
        org=save('01','organization',{'target_doctype':'Medical Department','label':PREFIX+'科室-'+nonce,'code':PREFIX+'ORG-'+nonce})
        org=act(org,'apply_master');department=org['result']['result']['activation']['name']
        assert frappe.db.exists('Medical Department',department);yes('organization confirmation actually creates native department')
        reject(lambda:act(org,'apply_master'),'already-applied master cannot repeat a new activation')
        source=frappe.get_doc('Medical Department',department)
        amend=save('01','organization',{'target_doctype':'Medical Department','target_name':department,'label':PREFIX+'科室修订-'+nonce,'operation':'Update','expected_source_version':'stale','reason':'【演示】来源版本检查'})
        reject(lambda:act(amend,'apply_master'),'stale native source cannot be overwritten')
        amend=act(amend,'save',data={'expected_source_version':str(source.modified)})
        reject(lambda:act(amend,'apply_master'),'native identity rename cannot silently rewrite historical references')
        assert frappe.db.get_value('Medical Department',department,'department')==department;yes('failed rename preserves native identity and label')
        recode=save('01','organization',dict(target_doctype='Medical Department',target_name=department,label=department,code=PREFIX+'OTHER-'+nonce,operation='Update',expected_source_version=str(source.modified),reason='【演示】不允许静默换码'))
        reject(lambda:act(recode,'apply_master'),'organization update cannot silently change the retained local identifier')
        onboarding=save('01','onboarding',dict(email='qa_v11_onboard_'+nonce+'@example.invalid',full_name='【演示】身份核验人员',employee_number=PREFIX+'EMP-'+nonce,department=department))
        onboarding=act(onboarding,'apply_master');onboarded=onboarding['result']['result']['activation'];account=onboarded['name']
        assert frappe.db.get_value('User',account,'enabled') and frappe.db.get_value('Healthcare Practitioner',onboarded['practitioner'],'user_id')==account;yes('onboarding creates an unprivileged account and one native practitioner in one transaction')
        duplicate_staff=save('01','onboarding',dict(email='qa_v11_duplicate_'+nonce+'@example.invalid',full_name='【演示】重复工号',employee_number=PREFIX+'EMP-'+nonce,department=department))
        reject(lambda:act(duplicate_staff,'apply_master'),'same institutional employee number cannot create a second account')
        failed_email='qa_v11_failure_'+nonce+'@example.invalid'
        failed=save('01','onboarding',dict(email=failed_email,full_name='【演示】回滚验证',employee_number=PREFIX+'FAIL-'+nonce,department=department))
        from rehab import admin_commands as commands
        native_create=commands.native_doc
        def fail_practitioner(doctype,values,name=None):
            if doctype=='Healthcare Practitioner':frappe.throw('【演示】模拟实际原生医务档案写入失败')
            return native_create(doctype,values,name)
        with patch.object(commands,'native_doc',fail_practitioner):reject(lambda:act(failed,'apply_master'),'native practitioner failure rolls back the whole onboarding transaction')
        assert not frappe.db.exists('User',failed_email);yes('failed onboarding leaves no partial login account')
        employee=frappe.db.get_value('Employee',{'company':f['company'],'status':'Active'},'name')
        if employee and not frappe.has_permission('Employee','read',doc=employee):
            hr_email='qa_v11_hr_forbidden_'+nonce+'@example.invalid'
            hr=save('01','onboarding',dict(email=hr_email,full_name='【演示】人事授权校验',employee_number=PREFIX+'HR-'+nonce,department=department,employee=employee))
            reject(lambda:act(hr,'apply_master'),'technical onboarding cannot link an unreadable native HR employee')
            assert not frappe.db.exists('User',hr_email);yes('unauthorized HR binding leaves the login directory unchanged')
        account='qa_v11_identity_'+nonce+'@example.invalid'
        frappe.get_doc(dict(doctype='User',email=account,first_name='【演示】独立身份绑定',enabled=1,user_type='System User',send_welcome_email=0,roles=[dict(role='Rehab Staff Account')])).insert();frappe.db.commit()
        practitioner=frappe.get_doc(dict(doctype='Healthcare Practitioner',first_name='【演示】V11身份-'+nonce,department=department));practitioner.insert();frappe.db.commit()
        binding=save('01','identity',dict(staff=practitioner.name,user=account,evidence_reference='QA-IDENTITY-'+nonce,expected_source_version=str(practitioner.modified)))
        binding=act(binding,'apply_master');assert frappe.db.get_value('Healthcare Practitioner',practitioner.name,'user_id')==account;yes('verified identity binds the actual native practitioner')
        assert not {'Physician','Rehab Physician','Rehab Therapist','Rehab Clinical Reviewer'}&set(frappe.get_roles(account));yes('identity binding does not add clinical execution or signing roles')
        second=frappe.get_doc(dict(doctype='Healthcare Practitioner',first_name='【演示】V11冲突-'+nonce,department=department));second.insert();frappe.db.commit()
        conflict=save('01','identity',dict(staff=second.name,user=account,evidence_reference='QA-CONFLICT-'+nonce,expected_source_version=str(second.modified)))
        reject(lambda:act(conflict,'apply_master'),'one native account cannot bind two clinical identities')
        conflict=act(conflict,'save',data={'user':'Guest'})
        reject(lambda:act(conflict,'apply_master'),'guest account cannot become a clinical staff identity')
        source=frappe.get_doc('Healthcare Practitioner',practitioner.name)
        lifecycle=save('01','staff_change',dict(staff=source.name,change_type='停用',responsible=f['users']['admin']['user'],valid_from=str(add_to_date(now_datetime(),minutes=-1)),expected_source_version=str(source.modified),reason='【演示】行政交接核对，不能冒充治疗接收',reviewer=f['users']['reviewer']['user']))
        lifecycle=act(lifecycle,'staff_change_prepare');todo=lifecycle['result']['result']['handoff_tasks'][0]['name']
        assert frappe.db.exists('ToDo',todo) and frappe.db.get_value('ToDo',todo,'status')=='Open' and frappe.db.get_value('User',account,'enabled');yes('staff preparation creates a real open administrative task without disabling the account')
        lifecycle=act(lifecycle,'staff_change_prepare');assert lifecycle['result']['result']['handoff_tasks'][0]['name']==todo;yes('repeated staff preparation reuses the source-owned administrative task')
        assert not lifecycle['result']['result']['staff_handoff']['clinical_transfer_created'];yes('administrative preparation does not impersonate clinical task acceptance')
        lifecycle=act(lifecycle,'submit');user('reviewer');lifecycle=act(lifecycle,'approve',dict(reason='【演示】独立确认来源及已清职责'));user('admin');lifecycle=act(lifecycle,'activate')
        assert not frappe.db.get_value('User',account,'enabled') and frappe.db.get_value('Healthcare Practitioner',source.name,'user_id')==account and lifecycle['result']['result']['staff_handoff']['actual_applied'];yes('reviewed lifecycle change disables only the cleared account and preserves historical identity')
        ordinary=f['users']['ordinary']['user']
        baseline_roles=set(frappe.get_roles(ordinary))
        profile=approved('02','role_profile',dict(role_name=PREFIX+'OWNER-'+nonce,role_code='QA-OWNER-'+nonce,matrix=[dict(doctype='Rehab Order',read=True,if_owner=True)],scope='【演示】仅业务说明，实际沿用原生范围',scope_mode='existing_native'))
        user('admin');profile=act(profile,'activate');profile=act(profile,'assign',dict(user=ordinary,reason='【演示】原生本人记录权限'))
        role_name=profile['result']['result']['activation']['name'];permission=frappe.get_all('Custom DocPerm',filters={'role':role_name},fields=['read','if_owner','submit','cancel','delete','share'])
        assert len(permission)==1 and permission[0]['read'] and permission[0]['if_owner'] and not any(permission[0][key] for key in ('submit','cancel','delete','share')) and baseline_roles<=set(frappe.get_roles(ordinary));yes('native role publishes owner-scoped actions and preserves existing legal roles')
        same_code=save('02','role_profile',dict(role_name=PREFIX+'DUPLICATE-'+nonce,role_code='qa-owner-'+nonce,matrix=[dict(doctype='Rehab Order',read=True)],scope='【演示】相同编码不同名称',reviewer=f['users']['reviewer']['user']))
        reject(lambda:act(same_code,'submit'),'same normalized role code cannot be submitted by another role record')
        role_bad=save('02','role_profile',dict(role_name=PREFIX+'FAKE-SCOPE-'+nonce,role_code='QA-FAKE-'+nonce,matrix=[dict(doctype='Rehab Order',read=True)],scope='说明',sensitive_fields='【演示】未实现的脱敏范围',reviewer=f['users']['reviewer']['user']))
        reject(lambda:act(role_bad,'submit'),'custom masking text cannot be approved as an effective native restriction')
        profile=act(profile,'revoke',{'reason':'【演示】停用自定义角色，保留其他岗位'})
        assert frappe.db.get_value('Role',role_name,'disabled') and baseline_roles<=set(frappe.get_roles(ordinary));yes('role revocation disables its source without removing other roles')
        from frappe.model import get_permitted_fields
        field_user=onboarded['name'];field_name='native_appointment'
        before_level=frappe.get_meta('Rehab Treatment Task').get_field(field_name).permlevel
        assert field_name not in get_permitted_fields('Rehab Treatment Task',user=field_user,permission_type='read')
        fields_profile=approved('02','role_profile',dict(role_name=PREFIX+'FIELDS-'+nonce,role_code='QA-FIELDS-'+nonce,scope='【演示】已有字段层级，不变更全局字段定义',matrix=[dict(doctype='Rehab Treatment Task',read=True),dict(doctype='Rehab Treatment Task',permlevel=1,read=True)]))
        user('admin')
        reject(lambda:act(fields_profile,'activate'),'technical administrator cannot grant a field level absent from own native authority')
        frappe.set_user('Administrator');fields_profile=act(fields_profile,'activate')
        user('admin');reject(lambda:act(fields_profile,'assign',dict(user=field_user,reason='【演示】不可转授自身未持有字段级')),'current administrator without native field authority cannot distribute a role published by Administrator')
        assert field_name not in get_permitted_fields('Rehab Treatment Task',user=field_user,permission_type='read')
        frappe.set_user('Administrator');native_role=frappe.get_doc('Role',fields_profile['result']['result']['activation']['name']);native_role.disabled=1;native_role.save();frappe.db.commit()
        try:reject(lambda:act(fields_profile,'assign',dict(user=field_user,reason='【演示】不可分配已停用原生角色')),'disabled native role cannot be distributed even while its administration record remains Active')
        finally:
            native_role.reload();native_role.disabled=0;native_role.save();frappe.db.commit()
        fields_profile=act(fields_profile,'assign',dict(user=field_user,reason='【演示】核对真实字段可读性'))
        yes('currently authorized distributor can assign the enabled unchanged published role')
        assert field_name in get_permitted_fields('Rehab Treatment Task',user=field_user,permission_type='read') and frappe.get_meta('Rehab Treatment Task').get_field(field_name).permlevel==before_level;yes('native field level really changes readable fields without changing global field definitions')
        fields_profile=act(fields_profile,'revoke',dict(reason='【演示】收回来源字段权限'))
        assert field_name not in get_permitted_fields('Rehab Treatment Task',user=field_user,permission_type='read');yes('native field access disappears when only its source-owned role is disabled')
        from rehab import admin_v11_api as W
        user('admin');review_data=dict(role_name=PREFIX+'REVIEW-'+nonce,role_code='QA-REVIEW-'+nonce,scope='【演示】被派审核仅核对本申请',matrix=[dict(doctype='Rehab Order',read=True)],reviewer=f['users']['business']['user'])
        reviewed=save('02','role_profile',review_data)
        user('business');assert not ({'System Manager','Rehab System Administrator'}&set(frappe.get_roles())) and '02' in A.bootstrap()['capabilities']['modules'];yes('assigned business reviewer enters permissions review without receiving a technical role')
        reject(lambda:A.detail(reviewed['name'],'02'),'reviewer cannot read an unsubmitted draft merely because their name is selected')
        user('admin');reviewed=act(reviewed,'submit')
        other=save('02','role_profile',{**review_data,'role_name':PREFIX+'OTHER-REVIEW-'+nonce,'role_code':'QA-OTHER-REVIEW-'+nonce,'reviewer':f['users']['reviewer']['user']});other=act(other,'submit')
        user('business');listing=A.list_records('02',mode='records',company=f['company']);assert reviewed['name'] in {row['name'] for row in listing['rows']} and all(row['reviewer']==frappe.session.user for row in listing['rows']);yes('review listing contains only currently assigned institutional applications')
        reject(lambda:A.detail(other['name'],'02'),'reviewer cannot open another assigned reviewer application by identifier')
        reject(lambda:act(other,'approve',dict(reason='【演示】不能越权审核他人申请')),'reviewer cannot approve another assigned reviewer application')
        reject(lambda:A.detail('Rehab Therapist','02','roles'),'reviewer cannot browse native role detail')
        reject(lambda:A.role_matrix('Rehab Therapist'),'reviewer cannot browse native permission matrices')
        reject(lambda:A.lookup('02','users'),'reviewer cannot search the staff directory through permission options')
        options=A.options('02');assert options['companies'] and not any(options[key] for key in ('roles','users','staff','role_permlevels','grantable_doctypes'));yes('review options expose only authorized institution selection')
        workspace=W.workspace('02','12-02-06',record=reviewed['name'],company=f['company']);assert workspace['record']['name']==reviewed['name'] and workspace['capabilities']['approve'] and workspace['capabilities']['return_'] and not any(workspace['capabilities'][key] for key in ('save','copy','activate','assign','revoke'));yes('assigned review workspace offers only approve and return actions')
        reviewed=act(reviewed,'approve',dict(reason='【演示】独立核对拟议权限，不授予临床权限'));assert reviewed['status']=='Approved';yes('assigned nontechnical reviewer can approve their own assigned application')
        for action in ('save','activate','assign','revoke'):
            reject(lambda action=action:act(reviewed,action,dict(user=field_user,reason='【演示】审核职责不能实施权限变更')),'review-only authority cannot '+action+' permission configuration')
        reject(lambda:save('02','role_profile',review_data),'review-only authority cannot create a new permission application')
        reject(lambda:W.copy_version('02',reviewed['name'],reviewed['version'],str(uuid.uuid4())),'review-only authority cannot clone a permission application')
        reject(lambda:attach(reviewed,'unauthorized-review-upload'),'review-only authority cannot upload or amend permission evidence')
        user('admin');returned=save('02','role_profile',{**review_data,'role_name':PREFIX+'RETURN-'+nonce,'role_code':'QA-RETURN-'+nonce});returned=act(returned,'submit')
        user('business');returned=act(returned,'return',dict(reason='【演示】退回补充用途'));assert returned['status']=='Returned' and not returned['result']['can_edit'];yes('assigned reviewer can return an application without acquiring edit rights')
        user('doctor');reject(lambda:A.list_records('02',mode='records',company=f['company']),'ordinary clinical reviewer role still cannot enter permissions management')
        user('admin')
        baseline_roles=set(frappe.get_roles(ordinary))
        original_scope=dict(user=ordinary,allow='Medical Department',for_value=f['department'],applicable_for='Rehab Order',apply_to_all_doctypes=0)
        existing_scope=frappe.db.get_value('User Permission',original_scope,'name')
        permission=frappe.get_doc('User Permission',existing_scope) if existing_scope else frappe.get_doc(dict(doctype='User Permission',**original_scope)).insert();frappe.db.commit()
        limited=approved('02','temporary_access',dict(staff=ordinary,purpose='【演示】明确科室临时范围',scope='【演示】仅指定原生科室范围',valid_from=str(add_to_date(now_datetime(),minutes=-1)),valid_to=str(add_to_date(now_datetime(),hours=1)),grant_scope=[dict(allow='Medical Department',for_value=department,applicable_for='Rehab Order')]))
        user('admin');limited=act(limited,'activate');owned=limited['result']['result']['activation']['grants'][0]
        assert owned['owned'] and frappe.db.exists('User Permission',owned['name']) and frappe.db.exists('User Permission',permission.name);yes('temporary access creates only a named source-owned native scope')
        limited=act(limited,'revoke',{'reason':'【演示】撤权保留原生合法范围'});assert not frappe.db.exists('User Permission',owned['name']) and frappe.db.exists('User Permission',permission.name);yes('temporary scope revocation preserves prior independent permission')
        # An isolated native read-only role proves the new encounter dimension
        # changes actual list/document reads, not merely administration JSON.
        frappe.set_user('Administrator')
        patient=frappe.get_doc(dict(doctype='Patient',first_name='【演示】V11范围患者-'+nonce,sex='Male'));patient.insert()
        appointment_type=frappe.db.get_value('Appointment Type',{},'name');assert appointment_type
        encounters=[]
        for index in (1,2):
            encounter=frappe.get_doc(dict(doctype='Patient Encounter',patient=patient.name,company=f['company'],practitioner=onboarded['practitioner'],medical_department=department,appointment_type=appointment_type,encounter_date=today(),encounter_time='10:0'+str(index)+':00'));encounter.insert();encounters.append(encounter.name)
        scope_role=frappe.get_doc(dict(doctype='Role',role_name=PREFIX+'VISIT-'+nonce,desk_access=1));scope_role.insert()
        from frappe.permissions import add_permission
        add_permission('Patient Encounter',scope_role.name)
        scope_user=frappe.get_doc('User',onboarded['name']);scope_user.append('roles',dict(role=scope_role.name));scope_user.save()
        initial=frappe.get_doc(dict(doctype='User Permission',user=scope_user.name,allow='Patient Encounter',for_value=encounters[0],applicable_for='Patient Encounter',apply_to_all_doctypes=0));initial.insert();frappe.db.commit();frappe.clear_cache(user=scope_user.name)
        frappe.set_user(scope_user.name)
        assert frappe.get_list('Patient Encounter',filters={'name':['in',encounters]},pluck='name')==[encounters[0]] and not frappe.has_permission('Patient Encounter','read',doc=encounters[1]);yes('existing encounter whitelist really limits native reads before the temporary grant')
        visit_data=dict(staff=scope_user.name,purpose='【演示】仅第二次就诊临时范围',scope='【演示】不授予该患者全历史',valid_from=str(add_to_date(now_datetime(),minutes=-1)),valid_to=str(add_to_date(now_datetime(),hours=1)),grant_scope=[dict(allow='Patient Encounter',for_value=encounters[1],applicable_for='Patient Encounter',patient=patient.name)])
        visit_grant=approved('02','temporary_access',visit_data)
        frappe.set_user('Administrator');visit_grant=act(visit_grant,'activate');visit_permission=visit_grant['result']['result']['activation']['grants'][0]['name'];assert visit_permission
        frappe.set_user(scope_user.name)
        assert set(frappe.get_list('Patient Encounter',filters={'name':['in',encounters]},pluck='name'))==set(encounters) and frappe.has_permission('Patient Encounter','read',doc=encounters[1]);yes('approved encounter grant changes actual native list and document reads only for the selected visit')
        overlap=approved('02','temporary_access',visit_data);frappe.set_user('Administrator');overlap=act(overlap,'activate')
        assert overlap['result']['result']['activation']['grants'][0]['name']==visit_permission;visit_grant=act(visit_grant,'revoke',dict(reason='【演示】首申请撤权'))
        assert frappe.db.exists('User Permission',visit_permission);yes('overlapping approved scope retains the shared source-owned permission while another grant remains active')
        overlap=act(overlap,'revoke',dict(reason='【演示】最后申请撤权'));frappe.set_user(scope_user.name)
        assert frappe.get_list('Patient Encounter',filters={'name':['in',encounters]},pluck='name')==[encounters[0]] and not frappe.has_permission('Patient Encounter','read',doc=encounters[1]);yes('final scope revocation restores actual prior native reads without deleting the original whitelist')
        mismatch=approved('02','temporary_access',{**visit_data,'grant_scope':[{**visit_data['grant_scope'][0],'patient':'QA-UNRELATED-PATIENT'}]})
        frappe.set_user('Administrator');reject(lambda:act(mismatch,'activate'),'encounter scope cannot be attached to a different patient identity')
        wrong_relation=approved('02','temporary_access',{**visit_data,'grant_scope':[{**visit_data['grant_scope'][0],'applicable_for':'Rehab Treatment Task'}]})
        frappe.set_user('Administrator');reject(lambda:act(wrong_relation,'activate'),'scope without a real controlled Link cannot be reported as an effective permission')
        private_scope=approved('02','temporary_access',{**visit_data,'grant_scope':[dict(allow='Rehab Patient Episode',for_value='QA-EPISODE',applicable_for='Rehab Treatment Execution')]})
        frappe.set_user('Administrator');reject(lambda:act(private_scope,'activate'),'private episode APIs cannot be granted through an ineffective native whitelist')
        user('admin')
        grant=approved('02','export_permission',dict(staff=ordinary,target_doctype='Rehab Order',output_actions=['print'],purpose='【演示】原有权限保留',valid_from=str(add_to_date(now_datetime(),minutes=-1)),valid_to=str(add_to_date(now_datetime(),hours=1))))
        user('admin');grant=act(grant,'activate');role=grant['result']['result']['activation']['role']
        assert role in frappe.get_roles(ordinary) and baseline_roles<=set(frappe.get_roles(ordinary));yes('output grant adds only the source-owned role')
        perms=frappe.get_all('Custom DocPerm',filters={'role':role},fields=['read','write','create','print','export','submit'])
        assert len(perms)==1 and perms[0]['print'] and not any(perms[0][key] for key in ('read','write','create','export','submit'));yes('output permission does not grant reading or signing')
        grant=act(grant,'revoke',{'reason':'【演示】撤销单一输出申请'});assert baseline_roles==set(frappe.get_roles(ordinary));yes('output revocation preserves pre-existing roles')
        expiry=approved('02','export_permission',dict(staff=ordinary,target_doctype='Rehab Order',output_actions=['print'],purpose='【演示】同步到期',valid_from=str(add_to_date(now_datetime(),minutes=-1)),valid_to=str(add_to_date(now_datetime(),hours=1))))
        user('admin');expiry=act(expiry,'activate');timed=frappe.get_doc(RECORD,expiry['name']);assert timed.title.startswith(PREFIX)
        # Controlled isolated fixture clock boundary; no production data is used.
        timed.valid_to=add_to_date(now_datetime(),minutes=-1);A.save_doc(timed);frappe.db.commit()
        user('ordinary');from rehab.admin_grants import expire_current_session
        expire_current_session();assert frappe.db.get_value(RECORD,timed.name,'status')=='Revoked' and baseline_roles==set(frappe.get_roles(ordinary));yes('existing session expires only its owned output grant')
        user('admin')
        reject(lambda:A.command('01','organization','save',str(uuid.uuid4()),data={'title':'bad','company':{'like':'%'}}),'filter injection rejected')
        therapy_label='【演示】V11治疗字典-'+nonce
        item_group=frappe.db.get_value('Item Group',{'is_group':0},'name');assert item_group
        dictionary=approved('03','dictionary',dict(target_doctype='Therapy Type',code=PREFIX+'PT-'+nonce,label=therapy_label,authority='Local',duration=20,item_code=PREFIX+'SERVICE-'+nonce,item_group=item_group),reviewer='doctor')
        user('admin');dictionary=act(dictionary,'activate');therapy=dictionary['result']['result']['activation']['name']
        assert therapy==therapy_label and frappe.db.get_value('Therapy Type',therapy,'therapy_type')==therapy_label;yes('professionally reviewed dictionary preserves native label and separate local code')
        assert frappe.db.exists('Item',PREFIX+'SERVICE-'+nonce) and not frappe.db.get_value('Therapy Type',therapy,'is_billable') and not frappe.db.exists('Item Price',{'item_code':PREFIX+'SERVICE-'+nonce});yes('native service item is linked without enabling billing or zero-price placeholder')
        duplicate=approved('03','dictionary',dict(target_doctype='Therapy Type',code=PREFIX+'PT-'+nonce,label=therapy_label+' duplicate',authority='Local',duration=20,item_code=PREFIX+'SERVICE-DUP-'+nonce,item_group=item_group),reviewer='doctor')
        user('admin');reject(lambda:act(duplicate,'activate'),'duplicate local code cannot create another native dictionary source')
        assert not frappe.db.exists('Item',PREFIX+'SERVICE-DUP-'+nonce);yes('failed duplicate does not leave a partial native service item')
        source=frappe.get_doc('Therapy Type',therapy)
        change=save('03','dictionary',dict(target_doctype='Therapy Type',target_name=therapy,code=PREFIX+'PT-'+nonce,label=therapy_label,authority='Local',duration=25,operation='Update',reason='【演示】时长修订',expected_source_version=str(source.modified),reviewer=f['users']['doctor']['user'],impact_acknowledged=True))
        change=act(change,'resource_impact');change=act(change,'submit');user('doctor');change=act(change,'approve',{'reason':'【演示】核对无未来占用'});user('admin');change=act(change,'activate')
        assert frappe.db.get_value('Therapy Type',therapy,'default_duration')==25 and change['result']['result']['activation']['before']['default_duration']==20;yes('dictionary change preserves old source snapshot and verified impact')
        qualification=approved('01','qualification',dict(staff=ordinary,department=f['department'],therapy_type=therapy,valid_from=str(add_to_date(now_datetime(),minutes=-1)),valid_to=str(add_to_date(now_datetime(),days=1)),evidence_reference='QA-QUALIFICATION-'+nonce),reviewer='doctor')
        user('admin');qualification=act(qualification,'activate')
        from rehab.admin_qualification import assert_current
        assert_current(ordinary,f['company'],f['department'],therapy,now_datetime(),add_to_date(now_datetime(),hours=1));yes('approved qualification is read by the real treatment credential guard')
        qualification=act(qualification,'revoke',{'reason':'【演示】核验撤销后不能继续排程'})
        reject(lambda:assert_current(ordinary,f['company'],f['department'],therapy,now_datetime(),add_to_date(now_datetime(),hours=1)),'revoked qualification blocks the actual treatment credential guard')
        acupoint=approved('03','dictionary',dict(target_doctype='Rehab Acupoint',code='QA-V11-'+nonce.upper(),label='【演示】V11专用核验词条-'+nonce,authority='Local',entry_kind='Meridian',source_reference='【演示】仅隔离QA自有合成词条，非临床词典或专业依据',source_version='QA-V11-'+nonce,location='【演示】隔离QA定位字段版本一'),reviewer='doctor')
        user('admin');acupoint=act(acupoint,'activate');entry_name=acupoint['result']['result']['activation']['name']
        assert acupoint['status']=='Pending Verification' and not frappe.db.get_value('Rehab Acupoint',entry_name,'enabled');yes('management approval leaves professional dictionary entry disabled and pending verification')
        reject(lambda:act(acupoint,'acupoint_preview'),'technical administrator cannot impersonate a clinical dictionary reviewer')
        user('doctor');acupoint=act(acupoint,'acupoint_preview');preview_digest=acupoint['result']['result']['acupoint_review']['digest']
        user('admin');entry=frappe.get_doc('Rehab Acupoint',entry_name);entry.location='【演示】隔离QA定位字段版本二';entry.save();frappe.db.commit()
        user('doctor');reject(lambda:act(acupoint,'acupoint_approve',dict(reason='【演示】核对过期预览',expected_digest=preview_digest,confirmed=True)),'changed professional location invalidates the reviewed source digest')
        acupoint=act(acupoint,'acupoint_preview');preview_digest=acupoint['result']['result']['acupoint_review']['digest']
        acupoint=act(acupoint,'acupoint_approve',dict(reason='【演示】隔离QA逐项核验合成来源及定位，禁止用于临床',expected_digest=preview_digest,confirmed=True))
        assert acupoint['status']=='Active' and frappe.db.get_value('Rehab Acupoint',entry_name,'enabled') and frappe.db.get_value('Rehab Acupoint',entry_name,'reviewed_by')==f['users']['doctor']['user'];yes('actual independent clinical source verification activates only the reviewed dictionary version')
        check=approved('06','security_check',dict(scope='【演示】独立安全检查',responsible=f['users']['responsible']['user'],scheduled_on=today()),reviewer='security')
        user('responsible');check=act(check,'start');check=attach(check)
        check=act(check,'feedback',dict(reason='【演示】实际检查证据',evidence_reference='QA-SECURITY-'+nonce,report_date=today()))
        user('security');check=act(check,'verify',dict(reason='【演示】正式报告独立核验',evidence_reference='QA-SECURITY-'+nonce));assert check['status']=='Completed';yes('security report must complete independent review before remediation')
        issue=approved('06','security_issue',dict(scope='【演示】明确授权范围',responsible=f['users']['responsible']['user'],due_on=today(),evidence_reference='QA-SECURITY-'+nonce,check_record=check['name']),reviewer='security')
        user('responsible');issue=act(issue,'start')
        reject(lambda:attach(issue,'fake',b'%PDF-1.7\nnot a readable report'),'PDF extension and signature cannot substitute for a complete readable report')
        from reportlab.pdfgen import canvas
        pdf_buffer=BytesIO();pdf=canvas.Canvas(pdf_buffer);pdf.drawString(40,740,'V11 ISOLATED QA TRUNCATION PROBE');pdf.save()
        reject(lambda:attach(issue,'truncated',pdf_buffer.getvalue()[:160]),'truncated PDF is rejected before it becomes administration evidence')
        classified={}
        for category in ('change_approval','implementation','selftest'):
            issue=attach(issue,category+'-'+nonce);classified[category]=issue['result']['result']['attachments'][-1]['name']
        assert len(set(classified.values()))==3;yes('three distinct readable reportlab PDFs retain their source classifications')
        feedback=dict(reason='【演示】责任人实际整改反馈',evidence_reference='QA-FEEDBACK-'+nonce,change_approval_reference='QA-CHANGE-'+nonce,implementation_reference='QA-IMPLEMENTATION-'+nonce,selftest_reference='QA-SELFTEST-'+nonce,classified_evidence=classified)
        reject(lambda:act(issue,'feedback',dict(reason='【演示】缺少分类材料',evidence_reference='QA-FEEDBACK-'+nonce)),'security remediation cannot substitute one unclassified PDF for three required evidence classes')
        issue=act(issue,'feedback',feedback)
        tests=[dict(key=key,passed=(key!='expiry'),evidence='【演示】场景证据'+key) for key in ('access','output','expiry','revocation')]
        reject(lambda:act(issue,'record_retest',dict(reason='self',evidence_reference='QA',checks=tests)),'remediation worker cannot self-close via independent retest')
        user('security');issue=act(issue,'record_retest',dict(reason='【演示】到期场景未通过',evidence_reference='QA-RETEST-'+nonce,checks=tests))
        assert issue['status']=='In Progress' and len(issue['result']['result']['retest_history'])==1;yes('failed security retest preserves evidence and returns remediation')
        user('responsible');issue=act(issue,'feedback',{**feedback,'reason':'【演示】再次实施反馈','evidence_reference':'QA-FEEDBACK-2-'+nonce})
        user('security');issue=act(issue,'record_retest',dict(reason='【演示】四项全部通过',evidence_reference='QA-RETEST-2-'+nonce,checks=[{**row,'passed':True} for row in tests]))
        assert issue['status']=='Completed' and len(issue['result']['result']['retest_history'])==2;yes('independent security closure keeps failed and successful retests')
        user('admin')
        # The isolated deployment record is explicitly a test attestation, never
        # a process invocation or production deployment claim.
        now=now_datetime()
        release=save('07','release',dict(app_version='qa-v11-synthetic-'+nonce,environment=SITE,responsible=f['users']['ops']['user'],window_start=str(add_to_date(now,hours=-1)),window_end=str(add_to_date(now,hours=1)),rollback_plan='【演示】不覆盖新增业务',business_approver=f['users']['business']['user'],it_approver=f['users']['reviewer']['user']))
        release=act(release,'submit');user('business');release=act(release,'approve',{'reason':'【演示】业务审批'});assert release['status']=='Pending Review';yes('one approval does not approve release')
        user('reviewer');release=act(release,'approve',{'reason':'【演示】技术审批'});assert release['status']=='Approved';yes('independent dual approval approves only the plan')
        reject(lambda:act(release,'activate'),'plan approval cannot manufacture deployment')
        user('ops');release=act(release,'start');execution_started=now_datetime();reject(lambda:act(release,'feedback',{'reason':'fake','evidence_reference':'fake'}),'generic feedback cannot fabricate release completion')
        release=attach(release);yes('non-admin named operations worker uploads evidence on own execution')
        actual=dict(reason='【演示】仅测试人工执行证据登记，无实际生产部署',evidence_reference='QA-PDF-'+nonce,execution_id='QA-EXEC-'+nonce,environment=SITE,started_at=str(execution_started),finished_at=str(now_datetime()),outcome='Succeeded',backup_reference='QA-BACKUP-'+nonce,backup_verified_at=str(add_to_date(now,minutes=-15)),deployed_version='qa-v11-synthetic-'+nonce)
        reject(lambda:act(release,'record_execution',{**actual,'environment':'rehab.myyr.top'}),'execution outside approved environment rejected')
        release=act(release,'record_execution',actual);assert release['status']=='Pending Verification';yes('actual execution evidence remains pending independent verification')
        verification=dict(reason='【演示】隔离复核',evidence_reference='QA-PDF-'+nonce,checks=[dict(key=key,passed=True,evidence='【演示】核对'+key) for key in ('version','login','business','evidence','new_business')])
        reject(lambda:act(release,'verify_execution',verification),'executor cannot independently verify own release')
        user('business');release=act(release,'verify_execution',verification);assert release['status']=='Completed';yes('independent verification closes evidenced execution')
        from rehab.admin_evidence import download
        file=release['result']['result']['attachments'][0]['name'];download(release['name'],file);assert frappe.local.response.filecontent.startswith(b'%PDF-');yes('evidence download rechecks actual source and bytes')
        user('ordinary');reject(lambda:download(release['name'],file),'unrelated clinical user cannot download administrative evidence')
        user('admin');assert len(A.list_records('07',mode='events',search=release['name'])['rows'])>=6;yes('release approval, execution and verification history persists')
        restore=approved('07','restore_drill',dict(isolated_target=SITE,backup_reference='QA-RESTORE-BACKUP-'+nonce,scope='【演示】数据库关系附件及签署证据',responsible=f['users']['ops']['user']))
        user('ops');restore=act(restore,'start');restore_started=now_datetime();restore=attach(restore)
        restore=act(restore,'record_execution',dict(reason='【演示】人工登记隔离恢复证据，无实际数据库恢复',evidence_reference='QA-RESTORE-'+nonce,execution_id='QA-RESTORE-EXEC-'+nonce,environment=SITE,started_at=str(restore_started),finished_at=str(now_datetime()),outcome='Succeeded',isolated_confirmed=True))
        user('business');restore=act(restore,'verify_restore',dict(reason='【演示】分别核对四类完整性',evidence_reference='QA-RESTORE-VERIFY-'+nonce,checks=[dict(key=key,passed=True,evidence='【演示】完整性证据'+key) for key in ('database','relationships','attachments','signatures')]))
        assert restore['status']=='Completed';yes('isolated allowed-target restore needs independent four-part completeness verification')
        f.update(latest_run=nonce,organization=org['name'],dictionary=dictionary['name'],dictionary_change=change['name'],release=release['name'],restore=restore['name'],output_grant=grant['name'],expired_output=expiry['name'],security_check=check['name'],security_issue=issue['name'],identity=binding['name'])
        fixture_path.write_text(json.dumps(f,ensure_ascii=False));fixture_path.chmod(0o600)
        (O/'admin-v11-qa-results.json').write_text(json.dumps(dict(passed=len(checks),failed=0,checks=checks),ensure_ascii=False,indent=2))
        print('ADMIN_V11_RESULT '+str(len(checks))+' passed 0 failed',flush=True)
    finally:frappe.db.rollback();frappe.destroy()

if __name__=='__main__':main()
