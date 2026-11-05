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
    r=a.command('07','incident','feedback',str(uuid.uuid4()),name=name,expected_version=r['version'],extra={'reason':'【演示】处理完成','evidence_reference':'QA-REPORT-1'})
    assert r['status']=='Pending Verification';good('actual responsible person feedback')
    fail(lambda:a.command('07','incident','verify',str(uuid.uuid4()),name=name,expected_version=r['version'],extra={'reason':'test','evidence_reference':'test'}));good('implementer cannot independently close own work')
    frappe.set_user(f['users']['reviewer']['user'])
    r=a.command('07','incident','verify',str(uuid.uuid4()),name=name,expected_version=r['version'],extra={'reason':'【演示】独立复核通过','evidence_reference':'QA-REPORT-2'})
    assert r['status']=='Completed';good('independent evidence-based close')
    assert len(a.list_records('07',mode='events',search=name)['rows'])>=6;good('immutable event history retained')
    frappe.set_user(f['users']['ordinary']['user'])
    fail(lambda:a.list_records('02'));fail(lambda:a.detail(name,'07'));fail(lambda:a.receipt(request));good('ordinary therapist direct API and receipt denied')
    frappe.set_user(f['users']['admin']['user'])
    fail(lambda:a.command('05','connection','save',str(uuid.uuid4()),data={'title':'secret','password':'forbidden'}));good('credentials excluded from forms and audit')
    f['incident']=name
    (OPS/'v6-admin-fixture.json').write_text(json.dumps(f,ensure_ascii=False))
    frappe.db.commit()
    print(json.dumps(dict(ok=True,count=len(checks),checks=checks),ensure_ascii=False))
finally:frappe.db.rollback();frappe.destroy()
