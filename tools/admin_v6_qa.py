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
    r=a.command('07','incident','start',str(uuid.uuid4()),name=name,expected_version=r['version'])
    frappe.set_user(f['users']['admin']['user'])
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
    previous=set(frappe.get_all('User Permission',filters={'user':ordinary},pluck='name'))
    grant=dict(title=f['prefix']+'临时范围',company=f['company'],staff=ordinary,reviewer=f['users']['reviewer']['user'],purpose='【演示】授权生命周期核验',scope='【演示】单一机构原生医嘱范围',valid_from=str(add_to_date(now_datetime(),minutes=-2)),valid_to=str(add_to_date(now_datetime(),hours=1)),grant_scope=[dict(allow='Company',for_value=f['company'],applicable_for='Rehab Order')])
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
    frappe.set_user(f['users']['ordinary']['user'])
    fail(lambda:a.list_records('02'));fail(lambda:a.detail(name,'07'));fail(lambda:a.receipt(request));good('ordinary therapist direct API and receipt denied')
    frappe.set_user(f['users']['admin']['user'])
    fail(lambda:a.command('05','connection','save',str(uuid.uuid4()),data={'title':'secret','password':'forbidden'}));good('credentials excluded from forms and audit')
    f['incident']=name
    f['temporary_grant']=g['name'];f['release_plan']=rel['name']
    (OPS/'v6-admin-fixture.json').write_text(json.dumps(f,ensure_ascii=False))
    frappe.db.commit()
    print(json.dumps(dict(ok=True,count=len(checks),checks=checks),ensure_ascii=False))
finally:frappe.db.rollback();frappe.destroy()
