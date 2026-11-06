"""End-to-end verification on the isolated V13 acceptance site only."""
import json,os,sys,time
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

root=Path('/home/zyd/frappe/operations/rehab-v13')
bench=Path('/home/zyd/frappe/rehab-bench')
sys.path.insert(0,str(root/'candidate'));os.chdir(bench/'sites')
import frappe,rehab
from frappe.utils import now_datetime
assert Path(rehab.__file__).resolve().is_relative_to(root/'candidate')
frappe.init('test_rehab_v13_20261106');frappe.connect()
assert frappe.conf.db_name=='test_rehab_v13_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
from rehab import operations_v13_api as A, operations_v13_store as S, operations_v13_devices as D
fixture=json.loads((root/'credentials.json').read_text())
company=fixture['company']; users={k:v['user'] for k,v in fixture['users'].items()}
passed=[]; ids={}

def actor(name):
    frappe.set_user(users.get(name,name));frappe.local.session.data.csrf_token='qa-only-read-and-isolated-write'

def ok(condition,label):
    assert condition,label
    passed.append(label)
    print('PASS',label,flush=True)

def denied(fn,label):
    save='v13_deny_'+uuid4().hex[:10]
    frappe.db.savepoint(save)
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError):
        frappe.db.rollback(save_point=save);frappe.clear_messages()
    else:raise AssertionError(label)
    ok(True,label)

def cmd(section,action,data,request=None):
    return A.command(section,action,request or str(uuid4()),company,department,data)

try:
    actor('manager')
    caps=A.bootstrap()['capabilities']
    ok(set(caps['operations_modules'])=={'01','02','03','04'} and len(caps['equipment_modules'])==3,'All seven approved route capabilities')
    raw=frappe.get_all('Rehab Treatment Execution',filters={'company':company,'status':'Ended'},
                       fields=['name','treatment_task','actual_end','patient','actor'],limit_page_length=30)
    source=next(x for x in raw if x.actual_end)
    department=frappe.db.get_value('Rehab Treatment Task',source.treatment_task,'department')
    day=str(source.actual_end)[:10]
    args=dict(start=day,end=day)
    before=frappe.db.get_value('Rehab Treatment Execution',source.name,'modified')
    overview=A.preview('09/01','overview',company,department,args)
    ok(overview['metrics']['executions']>=1 and overview['metrics']['patients']>=1,'Overview uses original actual clinical execution')
    rows=A.preview('09/01','drill',company,department,dict(args,source_digest=overview['source_digest']))
    ok(source.name in {r['name'] for r in rows},'Original metric membership survives authorized drill')
    denied(lambda:A.preview('09/01','drill',company,department,dict(args,source_digest='other')),'Different source digest is blocked')
    denied(lambda:cmd('09/01','freeze',args),'Unavailable or incomplete HIS cannot create a sealed finance snapshot')
    work=A.preview('09/02','workload',company,department,args)
    ok(len(work['runs'])>=1 and work['rule'],'Actual workload projection uses persisted execution')
    request=str(uuid4())
    data=dict(args,category='patient',group='day')
    report=cmd('09/03','report',data,request)
    ok(cmd('09/03','report',data,request)['name']==report['name'],'Same report request returns same job')
    denied(lambda:cmd('09/03','report',dict(data,group='project'),request),'Same request cannot change frozen parameters')
    frappe.db.commit()
    for _ in range(25):
        current=A.detail('09/03',report['name'])
        if current['status']!='Queued':break
        frappe.db.rollback();time.sleep(1)
    ok(current['status']=='Complete' and current['content']['metrics']['executions']>=1,'Actual isolated worker completed frozen report')
    ids['report']=report['name']
    ok(A.detail('09/03',report['name'])['content']['parameters']['start']==day,'Frozen report retains selected business date')
    actor('outsider')
    denied(lambda:A.detail('09/03',report['name']),'Unassigned account denied report data')
    denied(lambda:A.options('10/01'),'Unassigned account denied equipment data')
    actor('manager')
    resource=frappe.get_doc(dict(doctype='Rehab Resource',resource_type='Equipment',resource_name='【演示】V13 验收设备',
        display_label='QA-'+uuid4().hex[:8],company=company,department=department,enabled=0)).insert()
    ids['device']=resource.name
    S.create('Intake','【演示】协议验证设备来源',company,department,'Awaiting Activation',
        dict(vendor='【演示】适配',model='QA',firmware='FW1',identifier=resource.name), 'Rehab Resource',resource.name)
    queue=A.queue('10/01',company,department)
    ok(any(r['name']==resource.name and not r['available'] for r in queue['rows']),'Pending device intake is not schedulable')
    denied(lambda:cmd('10/03','protocol',dict(device=resource.name,version='V13-BAD',documentation='QA',
        mapping=[dict(source='count',target='repetitions',unit='min')])),'Invalid unit map rejected')
    protocol=cmd('10/03','protocol',dict(device=resource.name,version='QA-'+uuid4().hex[:8],
        documentation='隔离站厂家验证样本',mapping=[dict(source='duration',target='duration',unit='min')]))
    pv=protocol['content']['version']
    fail=cmd('10/03','verify',dict(name=protocol['name'],firmware='FW1',version=pv,
        evidence='测试错误单位',sample=dict(duration=dict(unit='s',value='2'))))
    ok(fail['status']=='Failed','Unit mismatch produces separate failed verification')
    verified=cmd('10/03','verify',dict(name=protocol['name'],firmware='FW1',version=pv,
        evidence='测试合法分钟',sample=dict(duration=dict(unit='min',value='2.5'))))
    ok(verified['content']['mapped']['duration']['value'] in ('150.0','150'),'Explicit minute to second conversion')
    submitted=cmd('10/03','submit_protocol',dict(name=protocol['name'],modified=str(protocol['modified']),
        verification=verified['name'],reviewer=users['reviewer']))
    approve=dict(name=protocol['name'],modified=str(submitted['modified']),decision='Approve',reason='隔离样本复核',confirmed=True)
    denied(lambda:cmd('10/03','publish',approve),'Protocol author cannot approve own submission')
    actor('reviewer')
    published=cmd('10/03','publish',approve)
    ok(published['status']=='Published','Independent verified protocol becomes effective')
    ids['protocol']=protocol['name']
    ok(not A.options('10/03')['device_identity_ready'],'Unconfigured manufacturer attestation is shown as unavailable')
    actor('manager')
    ok(frappe.db.get_value('Rehab Treatment Execution',source.name,'modified')==before,'Clinical source remains unchanged')
    frappe.db.commit()
    result=dict(checks=passed,ids=ids,department=department,day=day,clinical_unchanged=True)
    (root/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print('V13_ACCEPTANCE',len(passed),flush=True)
finally:
    frappe.db.rollback();frappe.destroy()
