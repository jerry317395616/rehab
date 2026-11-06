"""Verify performance, output and discipline workflows on isolated V13."""
import json,os,sys
from pathlib import Path
from datetime import datetime,timedelta
from unittest.mock import patch
from uuid import uuid4

root=Path('/home/zyd/frappe/operations/rehab-v13')
bench=Path('/home/zyd/frappe/rehab-bench')
sys.path.insert(0,str(root/'candidate'));os.chdir(bench/'sites')
import frappe,rehab
from frappe.utils import now_datetime
assert Path(rehab.__file__).resolve().is_relative_to(root/'candidate')
frappe.init('test_rehab_v13_20261106');frappe.connect()
assert frappe.conf.db_name=='test_rehab_v13_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
from rehab import operations_v13_api as A
source=json.loads((root/'result.json').read_text())
creds=json.loads((root/'credentials.json').read_text())
company,department=creds['company'],source['department']
manager,reviewer=(creds['users'][label]['user'] for label in ('manager','reviewer'))
checks=[]

def actor(user):
    frappe.set_user(user);frappe.local.session.data.csrf_token='qa-only'

def ok(condition,label):
    assert condition,label
    checks.append(label)
    print('PASS',label,flush=True)

def denied(fn,label):
    mark='v13_ops_'+uuid4().hex[:10]
    frappe.db.savepoint(mark)
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError):
        frappe.db.rollback(save_point=mark);frappe.clear_messages()
    else:raise AssertionError(label)
    ok(True,label)

def cmd(section,action,data):
    return A.command(section,action,str(uuid4()),company,department,data)

try:
    actor(manager)
    report=A.detail('09/03',source['ids']['report'])
    params=dict(name=report['name'],modified=str(report['modified']),mode='csv',reason='隔离验收导出用途',confirmed=True)
    actor('Administrator')
    user=frappe.get_doc('User',manager)
    user.set('roles',[entry for entry in user.roles if entry.role!='Rehab Report Exporter'])
    user.save()
    frappe.db.commit()
    actor(manager)
    denied(lambda:cmd('09/03','output',params),'Report viewing does not confer output permission')
    actor('Administrator')
    frappe.get_doc('User',manager).add_roles('Rehab Report Exporter')
    frappe.db.commit()
    actor(manager)
    out=cmd('09/03','output',params)
    A.download(out['name'])
    ok(b'\xef\xbb\xbf' in frappe.local.response.filecontent and b'csv' in frappe.local.response.content_type.encode(),
       'Authorized report output is generated from the frozen snapshot')
    denied(lambda:cmd('09/03','output',dict(params,mode='print')),'CSV grant does not confer printing permission')
    denied(lambda:cmd('09/03','output',dict(params,include_detail=True)),'CSV summary permission does not confer patient detail export')
    from rehab.operations_v13_capacity import approved_windows,minutes
    base=datetime(2026,11,2,8)
    ok(minutes([(base,base+timedelta(hours=3)),(base+timedelta(hours=1),base+timedelta(hours=4))])==240,
       'Overlapping downtime is counted once')
    with patch.dict(frappe.conf,{'rehab_v13_equipment_service_hours':{
        source['ids']['device']:dict(reference='验收演示容量依据',effective_from='2026-11-01',week={'1':[['08:00','17:00']]})}}):
        windows,ref=approved_windows(source['ids']['device'],base.date(),base.date())
        ok(minutes(windows)==540 and ref=='验收演示容量依据','Capacity is sourced from the authorized effective operating window')
        ok(approved_windows('unconfigured-test-device',base.date(),base.date())[0] is None,
           'Unconfigured capacity is unavailable rather than guessed')
    queued=cmd('09/03','report',dict(start=source['day'],end=source['day'],category='patient',group='project'))
    cancelled=cmd('09/03','cancel',dict(name=queued['name'],modified=str(queued['modified']),confirmed=True))
    ok(cancelled['status']=='Cancelled','Original generation task can be cancelled before worker opens it')
    denied(lambda:cmd('09/03','output',dict(params,name=cancelled['name'],modified=str(cancelled['modified']))),
           'Cancelled jobs cannot be exported')
    run=report['content']['rows'][0]
    denied(lambda:cmd('09/02','allocation',dict(execution=run['name'],reviewer=reviewer,reason='QA',
           allocations=[dict(user=run['actor'],percent=90)])),'Performance percentages cannot total less than 100')
    denied(lambda:cmd('09/02','seal',dict(start=source['day'],end=source['day'],deadline=source['day'])),
           'Unfinished dispute window cannot be sealed')
    day=now_datetime().date().isoformat()
    project=cmd('09/04','project',dict(content=dict(title='【演示】V13 学科服务专项',starts_on=day,ends_on=day,
        objective='隔离环境原合同范围示例',native_project='',team=[dict(user=user,role='Coordinator',responsibility='隔离验收')
        for user in (manager,reviewer)])))['project']
    active=cmd('09/04','activate_project',dict(name=project['name'],modified=str(project['modified']),reason='模拟履约已启用'))['project']
    ok(active['status']=='Active','Native service project activation')
    work=cmd('09/04','work',dict(name=project['name'],content=dict(title='【演示】调研成果',kind='Survey',
        assigned_to=manager,due_on=day,brief='核对原调查依据和真实日期',native_task='')))['work']
    revision=cmd('09/04','revision',dict(name=work['name'],content=dict(summary='【演示】实际调研摘要',
        body='仅用于隔离验收的已完成调研',assets=[],references=[],rights_basis='Original',rights_note='合成演示资料',
        no_patient_information=True,performed_on=day,participant_count=1)))['revision']
    submitted=cmd('09/04','review_revision',dict(name=revision['name'],modified=str(revision['modified']),
        decision='submit',reviewer=reviewer))['revision']
    actor(reviewer)
    approved=cmd('09/04','review_revision',dict(name=revision['name'],modified=str(submitted['modified']),
        decision='approve',reason='确认演示成果来源'))['revision']
    ok(approved['status']=='Approved','Independent review of actual discipline evidence')
    actor(manager)
    acceptance=cmd('09/04','acceptance',dict(project=project['name'],revisions=[revision['name']],
        reason='按演示合同收集实际已审核成果',reviewer=reviewer))
    ok(acceptance['status']=='Pending Review','Approved evidence opens independent service acceptance')
    actor(reviewer)
    returned=cmd('09/04','review_acceptance',dict(name=acceptance['name'],modified=str(acceptance['modified']),
        reason='需补交资源调查',decision='Return',confirmed=True,assignee=manager,due_on=day))
    ok(returned['status']=='Returned' and returned['content']['followup'],'Returned acceptance creates actual follow-up task')
    frappe.db.commit()
    (root/'operations-workflow-result.json').write_text(json.dumps(dict(checks=checks),ensure_ascii=False,indent=2))
finally:
    frappe.db.rollback();frappe.destroy()
