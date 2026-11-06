"""Exercise V15 against a real Frappe site made exclusively from QA data."""
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

import frappe
import rehab
from frappe.utils import add_days, nowdate
from frappe.utils.password import update_password

SITE = 'test_rehab_v15_20261106'
ROOT = Path('/home/zyd/frappe/operations/rehab-v15')
assert Path(rehab.__file__).resolve().is_relative_to(ROOT / 'candidate')
frappe.init(SITE)
frappe.connect()
assert frappe.conf.db_name == SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
from rehab import assessment_api as A, workbench_v15_api as W, workbench_v15_store as S

checks = []
def ok(value, label):
    assert value, label
    checks.append(label)
    print('PASS', label, flush=True)

def rejected(fn, label):
    try:
        fn()
    except (frappe.PermissionError, frappe.ValidationError, frappe.TimestampMismatchError):
        frappe.clear_messages()
    else:
        raise AssertionError(label)
    ok(True, label)

def call(action,data,request_id=None):
    result = W.command(action,request_id or str(uuid4()),data)
    frappe.db.commit()
    return result

def login(user):
    frappe.set_user(user)
    frappe.local.session.data.csrf_token = 'v15-isolated-acceptance'

def prepare():
    import secrets
    login('Administrator')
    from rehab.install import ensure_roles
    ensure_roles()
    frappe.reload_doc('rehab','doctype','rehab_workbench_entry',force=True)
    creds=json.loads((ROOT.parent/'rehab-v13/credentials.json').read_text())
    company=creds['company']
    dept=json.loads((ROOT.parent/'rehab-v13/result.json').read_text())['department']
    f=json.loads((ROOT.parent/'rehab-v11-20261106/v11-fixture.json').read_text())
    patient=f.get('patient')
    if not isinstance(patient,str) or not frappe.db.exists('Patient',patient):
        patient=frappe.db.get_value('Patient',{'patient_name':['like','【演示】%']},'name')
    assert patient and frappe.db.get_value('Patient',patient,'patient_name').startswith('【演示】')
    users={}
    for label,roles in {
        'manager':['Rehab Manager','Rehab Physician','Rehab Report Operator','Rehab Message Operations'],
        'sender':['Rehab Therapist','Rehab Workbench Dispatcher'],
        'receiver':['Rehab Therapist'],
        'outsider':['Rehab Therapist'],
        'summary':['Rehab Manager','Rehab Workbench Summary'],
    }.items():
        user=f'v15_{label}@example.invalid'
        password=secrets.token_urlsafe(20)
        doc=frappe.get_doc('User',user) if frappe.db.exists('User',user) else frappe.get_doc(dict(doctype='User',
            email=user,first_name='【演示】V15 '+label,enabled=1,user_type='System User',send_welcome_email=0)).insert(ignore_permissions=True)
        doc.add_roles(*roles)
        update_password(user,password)
        users[label]=dict(user=user,password=password)
    frappe.db.commit()
    encounter=frappe.db.get_value('Patient Encounter',{'patient':patient,'company':company,'docstatus':['!=',2]},'name')
    inpatient=frappe.db.get_value('Patient',patient,'inpatient_record')
    if inpatient and frappe.db.get_value('Inpatient Record',inpatient,'status') not in ('Admitted','Discharge Scheduled'):
        inpatient=None
    if inpatient:
        encounter=None
    if not inpatient and not encounter:
        active=frappe.db.sql('''select i.name,p.name as patient from `tabInpatient Record` i join tabPatient p
            on p.name=i.patient and p.inpatient_record=i.name where i.company=%s
            and i.status in ('Admitted','Discharge Scheduled') and i.docstatus!=2
            and p.patient_name like %s order by i.name limit 1''',(company,'【演示】%'),as_dict=True)
        if active:
            inpatient,patient=active[0].name,active[0].patient
    episode=None
    if inpatient or encounter:
        from rehab.patient_episode_api import create_episode
        login('Administrator')
        key=('ip:'+inpatient) if inpatient else ('pe:'+encounter)
        try:
            episode=create_episode(patient,key,'【演示】V15验收疗程',str(uuid4()))['episode']['name']
            frappe.db.commit()
        except (frappe.PermissionError,frappe.ValidationError):
            frappe.db.rollback()
            frappe.clear_messages()
            print('QA episode not available on this synthetic patient',flush=True)
    day=nowdate()
    names={}
    for label, due in (('today',day),('overdue',add_days(day,-1)),('transfer',day),('browser',day)):
        title='【演示】V15 '+label+' '+uuid4().hex[:7]
        login('Administrator')
        frappe.get_doc(dict(doctype='Patient Assessment Parameter',assessment_parameter=title)).insert(ignore_permissions=True)
        scale=frappe.get_doc(dict(doctype='Patient Assessment Template',assessment_name=title,
            assessment_description='【演示】仅用于隔离环境',scale_min=0,scale_max=1,
            parameters=[dict(assessment_parameter=title)])).insert(ignore_permissions=True)
        frappe.db.commit()
        login('Administrator' if inpatient or encounter else users['manager']['user'])
        args=dict(patient=patient,company=company,department=dept,care_setting='Inpatient' if inpatient else 'Outpatient',
            stage='Initial',due_date=due,assignments=[dict(template=scale.name,assignee=users['sender']['user'],role='Rehab Therapist')],
            request_id=str(uuid4()),inpatient_record=inpatient,patient_encounter=encounter)
        names[label]=A.assign_assessments(**args)['tasks'][0]['name']
        if episode:
            from rehab.patient_episode_api import add_source
            login('Administrator')
            add_source(episode,'assessments',names[label],str(uuid4()),'【演示】仅用于隔离流程核对',True)
        frappe.db.commit()
    base=dict(users=users,patient=patient,company=company,department=dept,day=day,names=names,episode=episode)
    os.umask(0o077)
    (ROOT/'credentials.json').write_text(json.dumps(base,ensure_ascii=False))
    return base

try:
    f = prepare() if '--prepare' in sys.argv else json.loads((ROOT/'credentials.json').read_text())
    if '--prepare' in sys.argv:
        print('V15_FIXTURES_READY',flush=True)
        sys.exit()
    user={name:login_info['user'] for name,login_info in f['users'].items()}
    company,dept,day=f['company'],f['department'],f['day']
    today,overdue,name=[f['names'][k] for k in ('today','overdue','transfer')]
    login(user['sender'])
    ok('01' in S.menus() and '02' not in S.menus(),'clinical actor sees personal and message menus only')
    personal=W.personal('Rehab Therapist',day)
    ok(today in {r['name'] for r in personal['rows']},'native assigned task appears on selected day')
    ok(overdue in {r['name'] for r in personal['unfinished']},'older assigned task is in unfinished queue')
    rejected(lambda:W.personal('Rehab Physician',day),'unauthorized role selection is rejected')
    rejected(lambda:W.verify('assessment',today,'wrong'),'stale task cannot start')
    detail=W.task('assessment',today)
    ok(W.verify('assessment',today,detail['version'])['route']=='/03/01','verification returns original assessment')
    rejected(lambda:W.verify('assessment',today,detail['version'],1,0),'bedside requires a separate identity confirmation')
    if detail['episode']:
        ok(W.verify('assessment',today,detail['version'],1,1)['episode']==detail['episode'],
           'bedside confirmation preserves the actual encounter and episode')
    baseline=W.task('assessment',overdue)
    r=call('nudge',dict(name=overdue,kind='assessment',version=baseline['version'],confirmed=True))
    duplicate=call('nudge',dict(name=overdue,kind='assessment',version=baseline['version'],confirmed=True))
    ok(r['name']==duplicate['name'] and duplicate['merged'],'near-duplicate reminders reuse original event')
    msg=W.message(r['name'])
    ok(msg['delivery']=='Delivered','in-app receipt separate from reading')
    request=str(uuid4())
    payload=dict(ids=[r['name'],'not-owned'],confirmed=True)
    read=call('read',payload,request)
    ok([i['status'] for i in read['items']]==['Skipped' if msg['read_at'] else 'Read','Skipped'],'bulk read returns per-item results')
    ok(W.receipt('read',request)==read and call('read',payload,request)==read,'read replay returns original outcome')
    ok(W.task('assessment',overdue)['status']==baseline['status'] and W.task('assessment',overdue)['due']==baseline['due'],
       'reading and reminder leave clinical task and deadline unchanged')
    login(user['outsider'])
    rejected(lambda:W.message(r['name']),'other recipient cannot read message even with identifier')
    rejected(lambda:W.task('assessment',today),'other therapist cannot retrieve original task')
    rejected(lambda:W.failures(company,dept),'normal user has no operational receipt access')
    login(user['sender'])
    layout=W.default_layout()
    rejected(lambda:call('layout',dict(role='Rehab Therapist',settings=dict(layout,hidden=['tasks']))),'required card cannot be hidden')
    saved=call('layout',dict(role='Rehab Therapist',settings=dict(layout,cards=['unfinished','tasks','patients','workload']),
                            version=W.personal('Rehab Therapist',day)['layout_version']))
    ok(W.personal('Rehab Therapist',day)['layout']['cards'][0]=='unfinished','layout is saved per user and role')
    rejected(lambda:call('layout',dict(role='Rehab Therapist',settings=layout)),'layout changes require fresh version')
    task=W.task('assessment',name)
    ok(user['receiver'] in {x['value'] for x in W.candidates(name,task['version'],search=user['receiver'])},'receiver role and department preview')
    rejected(lambda:call('transfer',dict(name=name,version=task['version'],receiver=user['receiver'],reason='QA',confirmed=False)),
             'transfer requires explicit confirmation')
    args=dict(name=name,version=task['version'],receiver=user['receiver'],reason='【演示】V15交接',confirmed=True,notify=True)
    request=str(uuid4())
    pending=call('transfer',args,request)
    ok(call('transfer',args,request)==pending,'transfer request is idempotent')
    ok(W.task('assessment',name)['actor']==user['sender'],'sender retains responsibility before acceptance')
    login(user['receiver'])
    handoff=W.transfer_detail(pending['name'])
    ok(handoff['can_receive'] and handoff['task']['due']==task['due'],'receiver sees original task and deadline')
    ok(any(m.get('assessment_transfer')==pending['name'] for m in W.inbox()),'receiver receives actual handoff notification')
    rejected(lambda:call('receive',dict(name=pending['name'],version='stale',confirmed=True)),'stale acceptance rejected')
    accepted=call('receive',dict(name=pending['name'],version=handoff['task']['version'],confirmed=True))
    ok(accepted['state']=='Accepted' and W.task('assessment',name)['actor']==user['receiver'],'receiver confirmation updates native responsibility')
    ok(W.task('assessment',name)['status']==task['status'] and W.task('assessment',name)['due']==task['due'],
       'transfer leaves clinical status, deadline and original ID unchanged')
    login(user['sender'])
    ok(W.transfer_detail(pending['name'])['state']=='Accepted' and name not in {r['name'] for r in W.personal('Rehab Therapist',day)['rows']},
       'old and new responsibility queues agree after acceptance')
    login(user['manager'])
    v=W.department(company,dept,day)
    ok(len(v['trend'])==7 and v['trend'][-1]['partial'] and v['cutoff'],'current partial date and seven-day range')
    ok(sum(r['assessment'] for r in v['workload'])==(v['totals']['assessment_finished'] or 0),
       'assessment work attribution reconciles to original completed count')
    ok(sum(r['treatment'] for r in v['workload'])==(v['totals']['treatment_finished'] or 0),
       'treatment work attribution reconciles to execution count')
    rejected(lambda:W.department(company,dept,day,v['cutoff'],'stale'),'stale snapshot cannot silently replace confirmed data')
    report=call('report',dict(company=company,department=dept,day=day,cutoff=v['cutoff'],snapshot=v['snapshot']))
    W.download(report['name'])
    ok(frappe.response.type=='download' and v['cutoff'] in frappe.response.filecontent.decode('utf-8-sig'),
       'authorized download carries explicit cutoff')
    login(user['receiver'])
    rejected(lambda:W.download(report['name']),'direct report link rechecks permission')
    print('V15_Frappe checks',len(checks),flush=True)
finally:
    frappe.db.rollback()
    frappe.destroy()
