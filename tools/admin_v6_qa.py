"""Real Frappe integration checks; QA-only, no external side effects."""
import json
import uuid
from pathlib import Path
import frappe
import rehab

OPS=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(OPS/'v6-candidate')
f=json.loads((OPS/'v6-admin-fixture.json').read_text())
frappe.init('test_rehab_outday_20261101');frappe.connect()
checks=[]
def good(name):checks.append(name)
def fail(fn):
    try:fn()
    except (frappe.ValidationError,frappe.PermissionError):return
    raise AssertionError('Expected controlled denial')

try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler
    from rehab import admin_api as a
    original_command=a.command
    def committed_command(*args,**kwargs):
        value=original_command(*args,**kwargs);frappe.db.commit();return value
    a.command=committed_command
    from rehab.admin_policy import RECORD,EVENT,COMMAND
    frappe.set_user(f['users']['admin']['user'])
    frappe.local.session.data.csrf_token='qa-internal-call-only'
    assert a.bootstrap()['full_name']=='【演示】系统管理员';good('session bootstrap and staff display name')
    for m in ['01','02','03','04','05','06','07']:
        assert isinstance(a.list_records(m)['rows'],list);assert a.options(m);good('native source '+m)
    matrix=a.role_matrix('Rehab Manager')
    expected={(int(p.permlevel or 0),int(p.if_owner or 0),int(p.read or 0)) for p in frappe.get_meta('Rehab Order').permissions if p.role=='Rehab Manager'}
    actual={(int(p.permlevel or 0),int(p.if_owner or 0),int(p.read or 0)) for p in matrix['permissions'] if p.parent=='Rehab Order'}
    assert actual==expected;good('role matrix combines current native and custom permissions per doctype')
    request=str(uuid.uuid4())
    data=dict(title=f['prefix']+'工单幂等核对',company=f['company'],reviewer=f['users']['reviewer']['user'],responsible=f['users']['admin']['user'],severity='中',channel='现场登记',scope='【演示】隔离环境测试',occurred_at='2026-11-05 10:00:00',reason='【演示】界面验证')
    r=a.command('07','incident','save',request,data=data)
    assert a.command('07','incident','save',request,data=data)['name']==r['name'];good('same request replays original receipt')
    fail(lambda:a.command('07','incident','save',request,data={**data,'title':'changed'}));good('same request with changed content rejected')
    assert a.receipt(request)['found'];good('unknown-receipt recovery')
    name=r['name'];version=r['version']
    fail(lambda:a.command('07','incident','submit',str(uuid.uuid4()),name=name,expected_version='stale'));good('stale optimistic version denied')
    r=a.command('07','incident','submit',str(uuid.uuid4()),name=name,expected_version=version)
    assert r['status']=='Pending Review';good('draft submitted without activation')
    fail(lambda:a.command('07','incident','approve',str(uuid.uuid4()),name=name,expected_version=r['version']));good('author cannot approve own change')
    frappe.set_user(f['users']['reviewer']['user'])
    r=a.command('07','incident','approve',str(uuid.uuid4()),name=name,expected_version=r['version'],extra={'reason':'【演示】独立审核'})
    assert r['status']=='Approved';good('designated independent review')
    r=a.command('07','incident','activate',str(uuid.uuid4()),name=name,expected_version=r['version'])
    assert r['status']=='Active';good('administrative workflow activation')
    frappe.set_user(f['users']['admin']['user'])
    r=a.command('07','incident','start',str(uuid.uuid4()),name=name,expected_version=r['version'])
    from io import BytesIO
    from reportlab.pdfgen import canvas
    from rehab.admin_policy import digest,canonical,controlled
    buffer=BytesIO();pdf=canvas.Canvas(buffer);pdf.drawString(50,760,'QA V6 ADMIN - DEMONSTRATION EVIDENCE - NOT A HOSPITAL REPORT');pdf.save();content=buffer.getvalue()
    with controlled():file=frappe.get_doc(dict(doctype='File',file_name=f['prefix']+'evidence.pdf',is_private=1,attached_to_doctype=RECORD,attached_to_name=name,content=content)).insert(ignore_permissions=True)
    import hashlib
    parent=frappe.get_doc(RECORD,name);parent.result_json=canonical(dict(attachments=[dict(name=file.name,file_name=file.file_name,sha256=hashlib.sha256(content).hexdigest(),data_digest=digest(json.loads(parent.data_json)))]));a.save_doc(parent);frappe.db.commit();r['version']=str(parent.modified)
    r=a.command('07','incident','feedback',str(uuid.uuid4()),name=name,expected_version=r['version'],extra={'reason':'【演示】处理完成','evidence_reference':'QA-REPORT-1'})
    assert r['status']=='Pending Verification';good('actual responsible person feedback')
    fail(lambda:a.command('07','incident','verify',str(uuid.uuid4()),name=name,expected_version=r['version'],extra={'reason':'test','evidence_reference':'test'}));good('implementer cannot independently close own work')
    frappe.set_user(f['users']['reviewer']['user'])
    r=a.command('07','incident','verify',str(uuid.uuid4()),name=name,expected_version=r['version'],extra={'reason':'【演示】独立复核通过','evidence_reference':'QA-REPORT-2'})
    assert r['status']=='Completed';good('independent evidence-based close')
    assert len(a.list_records('07',mode='events',search=name)['rows'])>=6;good('immutable event history retained')
    # A temporary data range never assigns a role, and revocation preserves all
    # native permissions that predated this specific request.
    frappe.set_user(f['users']['admin']['user'])
    from frappe.utils import add_to_date,now_datetime
    ordinary=f['users']['ordinary']['user']
    other_company=frappe.db.get_value('Company',{'name':['!=',f['company']]},'name')
    assert other_company
    baseline_filter=dict(user=ordinary,allow='Company',for_value=other_company,apply_to_all_doctypes=1)
    if not frappe.db.exists('User Permission',baseline_filter):frappe.get_doc(dict(doctype='User Permission',**baseline_filter)).insert()
    frappe.db.commit();frappe.clear_cache(user=ordinary)
    previous=set(frappe.get_all('User Permission',filters={'user':ordinary},pluck='name'))
    grant=dict(title=f['prefix']+'临时范围',company=f['company'],staff=ordinary,reviewer=f['users']['reviewer']['user'],purpose='【演示】授权生命周期核验',scope='【演示】单一机构原生医嘱范围',valid_from=str(add_to_date(now_datetime(),minutes=-2)),valid_to=str(add_to_date(now_datetime(),hours=1)),grant_scope=[dict(allow='Company',for_value=f['company'],applicable_for='Rehab Order')])
    unrestricted=f['users']['responsible']['user'];before_unrestricted=set(frappe.get_all('User Permission',filters={'user':unrestricted},pluck='name'))
    un=a.command('02','temporary_access','save',str(uuid.uuid4()),data={**grant,'title':f['prefix']+'保留原有无限制维度','staff':unrestricted})
    un=a.command('02','temporary_access','submit',str(uuid.uuid4()),name=un['name'],expected_version=un['version'])
    frappe.set_user(f['users']['reviewer']['user'])
    un=a.command('02','temporary_access','approve',str(uuid.uuid4()),name=un['name'],expected_version=un['version'],extra={'reason':'【演示】不改变原有合法范围'})
    un=a.command('02','temporary_access','activate',str(uuid.uuid4()),name=un['name'],expected_version=un['version'])
    assert before_unrestricted==set(frappe.get_all('User Permission',filters={'user':unrestricted},pluck='name'));good('temporary scope never narrows a previously unrestricted native dimension')
    un=a.command('02','temporary_access','revoke',str(uuid.uuid4()),name=un['name'],expected_version=un['version'],extra={'reason':'【演示】核对结束'})
    frappe.set_user(f['users']['admin']['user'])
    g=a.command('02','temporary_access','save',str(uuid.uuid4()),data=grant)
    g=a.command('02','temporary_access','submit',str(uuid.uuid4()),name=g['name'],expected_version=g['version'])
    frappe.set_user(f['users']['reviewer']['user'])
    g=a.command('02','temporary_access','approve',str(uuid.uuid4()),name=g['name'],expected_version=g['version'],extra={'reason':'【演示】核对范围'})
    g=a.command('02','temporary_access','activate',str(uuid.uuid4()),name=g['name'],expected_version=g['version'])
    assert g['result']['result']['activation']['role_assignment'] is False;good('temporary scope activates without role or signing assignment')
    fail(lambda:a.command('02','temporary_access','start',str(uuid.uuid4()),name=g['name'],expected_version=g['version']));good('temporary scope cannot evade expiry by switching into work-in-progress')
    frappe.set_user(f['users']['admin']['user'])
    g2=a.command('02','temporary_access','save',str(uuid.uuid4()),data={**grant,'title':f['prefix']+'并行临时范围'})
    g2=a.command('02','temporary_access','submit',str(uuid.uuid4()),name=g2['name'],expected_version=g2['version'])
    frappe.set_user(f['users']['reviewer']['user'])
    g2=a.command('02','temporary_access','approve',str(uuid.uuid4()),name=g2['name'],expected_version=g2['version'],extra={'reason':'【演示】独立并行范围'})
    g2=a.command('02','temporary_access','activate',str(uuid.uuid4()),name=g2['name'],expected_version=g2['version'])
    granted_names={p['name'] for p in g2['result']['result']['activation']['grants']}
    g=a.command('02','temporary_access','revoke',str(uuid.uuid4()),name=g['name'],expected_version=g['version'],extra={'reason':'【演示】撤销单一申请'})
    assert granted_names<=set(frappe.get_all('User Permission',filters={'user':ordinary},pluck='name'));good('revoking one temporary scope preserves parallel legitimate grant')
    g2=a.command('02','temporary_access','revoke',str(uuid.uuid4()),name=g2['name'],expected_version=g2['version'],extra={'reason':'【演示】并行申请结束'})
    assert previous==set(frappe.get_all('User Permission',filters={'user':ordinary},pluck='name'));good('revocation preserves pre-existing legitimate native authority')
    frappe.set_user(f['users']['admin']['user'])
    expiry=a.command('02','temporary_access','save',str(uuid.uuid4()),data={**grant,'title':f['prefix']+'到期收回'})
    expiry=a.command('02','temporary_access','submit',str(uuid.uuid4()),name=expiry['name'],expected_version=expiry['version'])
    frappe.set_user(f['users']['reviewer']['user'])
    expiry=a.command('02','temporary_access','approve',str(uuid.uuid4()),name=expiry['name'],expected_version=expiry['version'],extra={'reason':'【演示】到期核验'})
    expiry=a.command('02','temporary_access','activate',str(uuid.uuid4()),name=expiry['name'],expected_version=expiry['version'])
    timed=frappe.get_doc(RECORD,expiry['name']);assert timed.title.startswith(f['prefix'])
    timed.valid_to=add_to_date(now_datetime(),minutes=-1);a.save_doc(timed);frappe.db.commit()
    frappe.set_user(ordinary)
    from rehab.admin_grants import expire_current_session
    expire_current_session()
    assert frappe.db.get_value(RECORD,timed.name,'status')=='Revoked';assert previous==set(frappe.get_all('User Permission',filters={'user':ordinary},pluck='name'));good('existing session synchronously expires owned grants and keeps original authority')
    # Publishing a role and assigning that approved version are separate commands.
    frappe.set_user(f['users']['admin']['user'])
    role_data=dict(title=f['prefix']+'只读岗位',company=f['company'],reviewer=f['users']['reviewer']['user'],role_name=f['prefix']+uuid.uuid4().hex[:8],matrix=[dict(doctype='Rehab Order',read=True)],scope='【演示】仍受原患者与医嘱守卫限制')
    role=a.command('02','role_profile','save',str(uuid.uuid4()),data=role_data)
    role=a.command('02','role_profile','submit',str(uuid.uuid4()),name=role['name'],expected_version=role['version'])
    frappe.set_user(f['users']['reviewer']['user'])
    role=a.command('02','role_profile','approve',str(uuid.uuid4()),name=role['name'],expected_version=role['version'],extra={'reason':'【演示】核对只读矩阵'})
    role=a.command('02','role_profile','activate',str(uuid.uuid4()),name=role['name'],expected_version=role['version'])
    role_name=role['result']['result']['activation']['name']
    assert role_name not in frappe.get_roles(ordinary);good('role publication does not implicitly assign staff')
    role=a.command('02','role_profile','assign',str(uuid.uuid4()),name=role['name'],expected_version=role['version'],extra={'user':ordinary,'reason':'【演示】分配已审岗位'})
    assert role_name in frappe.get_roles(ordinary);good('explicit approved role assignment uses native user roles')
    role=a.command('02','role_profile','revoke',str(uuid.uuid4()),name=role['name'],expected_version=role['version'],extra={'reason':'【演示】岗位版本结束'})
    assert frappe.db.get_value('Role',role_name,'disabled');good('role revocation disables only the owned custom role')
    # Business and IT approval remain separate from actual deployment.
    frappe.set_user(f['users']['admin']['user'])
    release=dict(title=f['prefix']+'双岗位发布计划',company=f['company'],app_version='qa-v6-only',window_start=str(add_to_date(now_datetime(),days=1)),window_end=str(add_to_date(now_datetime(),days=1,hours=1)),rollback_plan='【演示】保留新增业务并撤回来源版本',business_approver=f['users']['security']['user'],it_approver=f['users']['reviewer']['user'])
    rel=a.command('07','release','save',str(uuid.uuid4()),data=release)
    rel=a.command('07','release','submit',str(uuid.uuid4()),name=rel['name'],expected_version=rel['version'])
    frappe.set_user(f['users']['security']['user'])
    rel=a.command('07','release','approve',str(uuid.uuid4()),name=rel['name'],expected_version=rel['version'],extra={'reason':'【演示】业务审核'})
    assert rel['status']=='Pending Review';good('business approval alone does not approve deployment plan')
    frappe.set_user(f['users']['reviewer']['user'])
    rel=a.command('07','release','approve',str(uuid.uuid4()),name=rel['name'],expected_version=rel['version'],extra={'reason':'【演示】信息科审核'})
    assert rel['status']=='Approved';good('separate business and IT actors approve the plan')
    fail(lambda:a.command('07','release','activate',str(uuid.uuid4()),name=rel['name'],expected_version=rel['version']));good('approved plan never fabricates a deployment result')
    # A formal security report must precede remediation registration. The actual
    # responsible worker sees only their own assigned case and cannot self-close.
    def attach_evidence(record):
        parent=frappe.get_doc(RECORD,record['name'])
        with controlled():proof=frappe.get_doc(dict(doctype='File',file_name=f['prefix']+'security-proof.pdf',is_private=1,attached_to_doctype=RECORD,attached_to_name=parent.name,content=content)).insert(ignore_permissions=True)
        value=json.loads(parent.result_json or '{}');value['attachments']=[dict(name=proof.name,file_name=proof.file_name,sha256=hashlib.sha256(content).hexdigest(),data_digest=digest(json.loads(parent.data_json)))];parent.result_json=canonical(value);a.save_doc(parent);frappe.db.commit();return a.project(parent)
    frappe.set_user(f['users']['admin']['user'])
    check_data=dict(title=f['prefix']+'正式安全检查',company=f['company'],reviewer=f['users']['reviewer']['user'],responsible=f['users']['admin']['user'],scope='【演示】隔离环境安全复测',scheduled_on=frappe.utils.today())
    report=a.command('06','security_check','save',str(uuid.uuid4()),data=check_data)
    report=a.command('06','security_check','submit',str(uuid.uuid4()),name=report['name'],expected_version=report['version'])
    frappe.set_user(f['users']['reviewer']['user'])
    report=a.command('06','security_check','approve',str(uuid.uuid4()),name=report['name'],expected_version=report['version'],extra={'reason':'【演示】检查计划核对'})
    report=a.command('06','security_check','activate',str(uuid.uuid4()),name=report['name'],expected_version=report['version'])
    fail(lambda:a.command('06','security_check','start',str(uuid.uuid4()),name=report['name'],expected_version=report['version']));good('coordinator cannot impersonate responsible worker acceptance')
    frappe.set_user(f['users']['admin']['user'])
    report=a.command('06','security_check','start',str(uuid.uuid4()),name=report['name'],expected_version=report['version'])
    report=attach_evidence(report)
    report=a.command('06','security_check','feedback',str(uuid.uuid4()),name=report['name'],expected_version=report['version'],extra={'reason':'【演示】实际检查完成','evidence_reference':'QA-DEMO-SEC-REPORT','report_date':frappe.utils.today()})
    frappe.set_user(f['users']['reviewer']['user'])
    report=a.command('06','security_check','verify',str(uuid.uuid4()),name=report['name'],expected_version=report['version'],extra={'reason':'【演示】独立核对正式PDF','evidence_reference':'QA-DEMO-SEC-VERIFICATION'})
    assert report['status']=='Completed';good('security check closes only with formal readable PDF and actual report date')
    frappe.set_user(f['users']['admin']['user'])
    issue_data=dict(title=f['prefix']+'分派安全整改',company=f['company'],reviewer=f['users']['reviewer']['user'],responsible=f['users']['responsible']['user'],scope='【演示】仅本人被分派问题',severity='中',due_on=frappe.utils.today(),evidence_reference='QA-DEMO-SEC-REPORT',check_record=report['name'])
    fail(lambda:a.command('06','security_issue','save',str(uuid.uuid4()),data={**issue_data,'check_record':name}));good('unrelated worklog cannot substitute a completed formal security report')
    issue=a.command('06','security_issue','save',str(uuid.uuid4()),data=issue_data)
    issue=a.command('06','security_issue','submit',str(uuid.uuid4()),name=issue['name'],expected_version=issue['version'])
    frappe.set_user(f['users']['reviewer']['user'])
    issue=a.command('06','security_issue','approve',str(uuid.uuid4()),name=issue['name'],expected_version=issue['version'],extra={'reason':'【演示】整改分派核对'})
    issue=a.command('06','security_issue','activate',str(uuid.uuid4()),name=issue['name'],expected_version=issue['version'])
    frappe.set_user(f['users']['responsible']['user'])
    assert a.detail(issue['name'],'06')['assigned_to']==frappe.session.user
    fail(lambda:a.detail(report['name'],'06'));good('responsible role reads own remediation but not unrelated reports')
    owned=a.list_records('06',mode='records',company=f['company'],search=f['prefix'])
    assert all(r.assigned_to==frappe.session.user for r in owned['rows']);good('responsible worklist enforces assignment in server query')
    issue=a.command('06','security_issue','start',str(uuid.uuid4()),name=issue['name'],expected_version=issue['version'])
    issue=attach_evidence(issue)
    issue=a.command('06','security_issue','feedback',str(uuid.uuid4()),name=issue['name'],expected_version=issue['version'],extra={'reason':'【演示】责任人实施完成','evidence_reference':'QA-DEMO-SEC-FIX'})
    fail(lambda:a.command('06','security_issue','verify',str(uuid.uuid4()),name=issue['name'],expected_version=issue['version'],extra={'reason':'not allowed','evidence_reference':'not allowed'}));good('responsible role submits evidence without gaining independent closure rights')
    frappe.set_user(f['users']['security']['user'])
    issue=a.command('06','security_issue','verify',str(uuid.uuid4()),name=issue['name'],expected_version=issue['version'],extra={'reason':'【演示】四项独立复测通过','evidence_reference':'QA-DEMO-SEC-RETEST','checks':[dict(name='演示场景'+str(i),passed=True,evidence='QA-DEMO-CASE-'+str(i)) for i in range(1,5)]})
    assert issue['status']=='Completed';good('independent security reviewer closes four evidenced retests')
    frappe.set_user(f['users']['ordinary']['user'])
    fail(lambda:a.list_records('02'));fail(lambda:a.detail(name,'07'));fail(lambda:a.receipt(request));good('ordinary therapist direct API and receipt denied')
    from rehab.admin_evidence import download
    fail(lambda:download(name,file.name));good('private evidence download rechecks parent authority')
    frappe.set_user(f['users']['admin']['user'])
    stored=frappe.get_doc('File',file.name)
    assert stored.has_permission('read') and not stored.has_permission('write');good('evidence ownership does not grant generic file write')
    fail(lambda:frappe.get_doc(dict(doctype='File',file_name='qa-copy.pdf',file_url=file.file_url,is_private=1,attached_to_doctype='User',attached_to_name=f['users']['admin']['user'])).insert(ignore_permissions=True));good('generic file URL copying cannot detach evidence authorization')
    fail(lambda:a.command('05','connection','save',str(uuid.uuid4()),data={'title':'secret','password':'forbidden'}));good('credentials excluded from forms and audit')
    f['incident']=name
    f['evidence_file']=file.name
    f['temporary_grant']=g['name'];f['release_plan']=rel['name']
    f['security_check']=report['name'];f['security_issue']=issue['name']
    (OPS/'v6-admin-fixture.json').write_text(json.dumps(f,ensure_ascii=False))
    frappe.db.commit()
    print(json.dumps(dict(ok=True,count=len(checks),checks=checks),ensure_ascii=False))
finally:frappe.db.rollback();frappe.destroy()
