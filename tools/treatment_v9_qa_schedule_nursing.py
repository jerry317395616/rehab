"""Real V9 arrival/nursing acceptance. Isolated QA database and synthetic facts only.

The two scheduled task fixtures below are deliberately arranged baseline sources,
not claims that a resource/credential optimizer approved a real treatment. No
execution or CA signature is fabricated, and no V7/V8 fixture file is modified.
"""
import json
import os
import secrets
import traceback
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import frappe
import rehab
from frappe.utils import nowdate, now_datetime, add_days

O = Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(O/'v6-candidate')
frappe.init('test_rehab_outday_20261101')
frappe.connect()
checks = []
failures = []


def ok(value):
    assert value


def step(label, fn):
    try:
        result = fn()
        frappe.db.commit()
        checks.append(label)
        print('PASS',label,flush=True)
        return result
    except Exception:
        frappe.db.rollback()
        failures.append(label)
        traceback.print_exc()
        print('FAIL',label,flush=True)


def denied(fn):
    savepoint = 'v9_denied_'+uuid4().hex[:12]
    frappe.db.savepoint(savepoint)
    try:
        fn()
    except (frappe.PermissionError,frappe.ValidationError):
        frappe.db.rollback(save_point=savepoint)
        frappe.clear_messages()
        return True
    raise AssertionError('Expected controlled source or workflow rejection')


def switch(user):
    frappe.set_user(user)
    frappe.local.session.data.csrf_token = 'isolated-v9-qa-only'


try:
    assert frappe.conf.db_name == 'test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import treatment_v9_api as A, treatment_v9_store as S
    from rehab import clinical_v8_api as C, clinical_v8_store as CS
    from rehab import scheduling_api as T, nursing_api as N
    from rehab.assessment_rules import digest
    from rehab.patient_portal_rules import canonical
    seed = json.loads((O/'v8-clinical-fixture.json').read_text())
    f = json.loads(json.dumps(seed))
    suffix = uuid4().hex[:8]
    f['prefix'] = 'QA-V9-TREATMENT-'+suffix
    doctor = f['users']['doctor']['user']
    switch('Administrator')
    assert frappe.db.get_value('Patient',f['patient'],'patient_name').startswith('【演示】')
    from frappe.utils.password import update_password
    def user(key,label,roles):
        name = 'qa_v9_'+key+'_'+suffix+'@example.invalid'
        password = secrets.token_urlsafe(30)
        roles = [role for role in roles if frappe.db.exists('Role',role)]
        frappe.get_doc(dict(doctype='User',email=name,first_name=label,enabled=1,user_type='System User',
                           send_welcome_email=0,roles=[dict(role=role) for role in roles])).insert(ignore_permissions=True)
        update_password(name,password,logout_all_sessions=True)
        f['users'][key] = dict(user=name,password=password,label=label)
        return name
    nurse = user('nurse','【演示】V9护理核验员',['Rehab Nurse','Nursing User'])
    receiver = user('receiver','【演示】V9接收医师',['Rehab Physician','Rehab Clinical Reviewer','Physician'])
    therapist = user('therapist','【演示】V9治疗核验员',['Rehab Therapist','Healthcare User'])
    outsider = user('outsider','【演示】V9非责任护士',['Rehab Nurse','Nursing User'])
    frappe.db.commit()
    frappe.clear_cache()
    switch(doctor)
    ctx = dict(patient=f['patient'],encounter=f['encounter'],episode=f['episode'])
    visit = CS.context(**ctx)
    company = visit.company
    f['company'] = company
    project = frappe.db.get_value('Rehab Order',f['v8_order'],'therapy_type')
    prescription = dict(schema='rehab-prescription-v1',duration_min=10,duration_max=30,period_kind='Calendar',period_days=1,period_limit=20,
                        gap_minutes=0,weekdays=[0,1,2,3,4,5,6],equipment='Optional',risk=dict(disposition='Clear',
                        assessed_at=str(now_datetime().replace(microsecond=0)),checks=[dict(key='qa_source',label='【演示】仅工程来源核验',result='Clear',finding='')],precautions='【演示】不得实际执行'))
    ccmd = lambda action,data:C.command(action,str(uuid4()),data)
    item = dict(kind='Treatment',care_setting='Inpatient' if f['encounter'].startswith('ip:') else 'Outpatient',therapy_type=project,
        sessions=8,start_date=nowdate(),end_date=add_days(nowdate(),7),order_term='Temporary',team=f['team'],execution_role='Rehab Therapist',
        clinical_reviewer=receiver,notes='【演示】V9隔离验收，禁止实际治疗',prescription=prescription,overlap_reason='【演示】独立工程验收来源')
    draft = ccmd('order_save',dict(ctx,content=dict(title='【演示】V9治疗管理验收 '+suffix,items=[item])))
    original = C.detail('04',draft['name'])['draft']
    checked = C.preview('04','duplicates',dict(name=original['name'],expected_modified=original['modified']))
    submitted = ccmd('order_submit',dict(name=original['name'],expected_modified=original['modified'],token=checked['token']))
    order_name = submitted['results'][0]['name']
    frappe.db.commit()
    switch(receiver)
    order = C.detail('04',order_name)
    ccmd('order_review',dict(name=order_name,expected_modified=order['modified'],decision='accept',note='【演示】仅确认工程资料，CA未连接不得执行'))
    frappe.db.commit()
    f['v9_order'] = order_name
    switch(doctor)
    order = T._order(order_name)
    room = frappe.db.get_value('Rehab Resource',{'company':company,'department':order.clinical_department,'resource_type':'Room','enabled':1},'name')
    assert room, 'QA fixture requires an existing demo room; do not fabricate resource approval'
    clock = now_datetime().replace(microsecond=0)
    assert clock.hour < 23, 'Run this daytime QA before the site day closes'
    def task_fixture(offset):
        start = clock+timedelta(minutes=1+offset)
        end = start+timedelta(minutes=20)
        doc = frappe.get_doc(dict(doctype=T.TASK,rehab_order=order_name,patient=order.patient,patient_name=order.patient_name,
            company=company,department=order.clinical_department,therapy_type=project,assigned_to=therapist,scheduled_by=doctor,
            starts_at=start,ends_at=end,room=room,status='Scheduled',clinical_notes_snapshot=order.clinical_notes,
            notes='【演示】V9验收基线来源，非资源预约通过证明',risk_acknowledged_by=doctor,risk_acknowledged_at=clock,
            request_key=digest(['v9-fixture',suffix,offset]),request_payload_digest=digest(['v9-fixture-data',suffix,offset])))
        return T._save(doc,'schedule')['name']
    task = task_fixture(0)
    other_task = task_fixture(30)
    f['v9_task'] = task
    f['v9_browser_task'] = other_task
    nursing = N.assign(task,nurse,requires_execution=0,request_id=uuid4().hex)['task']['name']
    nursing_browser = N.assign(other_task,nurse,requires_execution=0,request_id=uuid4().hex)['task']['name']
    f['v9_nursing_task'] = nursing
    f['v9_browser_nursing'] = nursing_browser
    frappe.db.commit()
    cmd = lambda action,data,request=None:A.command(action,request or str(uuid4()),data)

    for view in ('therapist','patient','group','resources','outpatient','events','orders'):
        step('real scheduling queue '+view,lambda view=view:A.queue('01',{'view':view,'company':company,'patient':f['patient']},1))
    step('native schedule detail and source risk timeline',lambda:A.detail('01',task))
    options = step('native current project staff resource options',lambda:A.preview('01','schedule_options',{'rehab_order':order_name}))
    bad = dict(rehab_order=order_name,assigned_to=therapist,starts_at=str(clock+timedelta(minutes=50)),ends_at=str(clock+timedelta(minutes=70)),room='missing-resource')
    step('invalid resource is a row-level preview rejection',lambda:ok(not A.preview('01','schedule_slot',dict(row=bad))['rows'][0]['ok']))
    failed = step('failed batch has durable failure receipt without creating task',lambda:cmd('schedule_save',dict(rows=[bad],risk_acknowledged=1,reason='【演示】拒绝无效资源')))
    if failed:
        step('batch never presents failed row as success',lambda:ok(failed['successful']==0 and failed['failed']==1))
    pref = step('personal calendar preferences save',lambda:cmd('schedule_preferences',dict(company=company,view='patient',start_hour=7,end_hour=19,slot_minutes=15,scope='visible',department='',area='')))
    if pref:
        switch(receiver)
        step('another clinician cannot read personal preferences',lambda:denied(lambda:S.read(pref['name'])))
        switch(doctor)

    switch(nurse)
    initial = A.detail('02',task)
    key = str(uuid4())
    arrival_data = dict(task=task,expected_modified=str(initial['task']['modified']),method='Manual',reason='【演示】核对本人和预约，行政到达',
        actual_at=str(clock),identity_confirmed=1,patient_name=frappe.db.get_value('Patient',f['patient'],'patient_name'),patient_id=f['patient'])
    arrived = step('actual nurse administrative arrival',lambda:cmd('checkin_arrive',arrival_data,key))
    if arrived:
        number = arrived['arrival']['queue_number']
        step('same arrival request has stable original queue number',lambda:ok(cmd('checkin_arrive',arrival_data,key)['arrival']['queue_number']==number))
        step('different arrival request deduplicates same appointment',lambda:ok(cmd('checkin_arrive',arrival_data)['arrival']['queue_number']==number))
        def arrival_action(action):
            value = A.detail('02',task)['arrival']
            result = cmd(action,dict(task=task,expected_modified=value['modified'],reason='【演示】本人实际办理'))
            assert result['arrival']['queue_number'] == number
            return result
        for action in ('checkin_call','checkin_call','checkin_miss','checkin_requeue','checkin_cancel','checkin_restore'):
            step('arrival workflow '+action,lambda action=action:arrival_action(action))
        step('arrival does not claim treatment started or completed',lambda:ok(frappe.db.get_value(T.TASK,task,'status')=='Scheduled' and not frappe.db.exists('Rehab Treatment Execution',{'treatment_task':task})))
    step('real nursing workbench source',lambda:A.detail('05',nursing))
    checked = step('nurse exact identity project frequency check',lambda:cmd('nursing_check',dict(nursing_task=nursing,expected_modified=str(frappe.db.get_value(N.TASK,nursing,'modified')),identity_checked=1,project_checked=1,frequency_checked=1,note='【演示】按原始康复医嘱核对，不声称HIS对接')))
    observed_at = str(now_datetime().replace(microsecond=0))
    observation = step('nursing observation incomplete draft is retained',lambda:cmd('nursing_observation_save',dict(task=nursing,phase='Before',facts='【演示】隔离护理事实',vitals={})))
    if observation:
        observation = step('actual nurse submits independent observation',lambda:cmd('nursing_observation_submit',dict(task=nursing,name=observation['name'],expected_modified=observation['modified'],phase='Before',observed_at=observed_at,facts='【演示】现场观察已记录，仅工程核验',vitals={'temperature':None,'pulse':72},late_reason='')))
        if observation:
            f['v9_observation'] = observation['name']
            step('final observation cannot be overwritten',lambda:denied(lambda:cmd('nursing_observation_save',dict(task=nursing,name=observation['name'],expected_modified=observation['modified'],facts='overwrite'))))
    handoff = step('nursing risk handover waits actual recipient',lambda:cmd('nursing_handover',dict(task=nursing,observation=observation['name'] if observation else '',occurred_at=observed_at,facts='【演示】需要接收医师核对的行政测试事实',handling='【演示】记录原事实并联系临床责任人，不声明已处理',recipient=receiver)))
    if handoff:
        f['v9_nursing_handoff'] = handoff['name']
        step('author cannot accept for recipient',lambda:denied(lambda:cmd('nursing_handover_accept',dict(name=handoff['name'],task=nursing,expected_modified=handoff['modified'],note='【演示】错误代接收',acknowledged=1))))
        switch(receiver)
        step('receiver has no general nursing task read grant',lambda:ok(not N.task_permission(frappe.get_doc(N.TASK,nursing),'read')))
        step('actual receiver can read exact handover source',lambda:ok(A.detail('05',nursing)['handovers'][0]['name']==handoff['name']))
        for action in ('nursing_handover_accept','nursing_handover_review'):
            def process(action=action):
                current = S.public(S.read(handoff['name']))
                return cmd(action,dict(name=handoff['name'],task=nursing,expected_modified=current['modified'],note='【演示】本人实际处理记录',acknowledged=1))
            step('actual physician '+action,process)
        switch(nurse)
        current = S.public(S.read(handoff['name']))
        step('original nurse separately records followup recheck',lambda:cmd('nursing_handover_recheck',dict(name=handoff['name'],task=nursing,expected_modified=current['modified'],note='【演示】本人复看事实已记录',acknowledged=1)))
        switch(outsider)
        step('unrelated nurse cannot read handover source',lambda:denied(lambda:S.read(handoff['name'])))
        switch(nurse)
    step('nursing workload keeps business identities separate',lambda:ok(any(r['kind']=='Observation' and r['count']>=1 for r in A.queue('05',{'view':'workload','patient':f['patient']},1)['summary'])))
    printing = dict(task=nursing,purpose='【演示】隔离护理条码输出验收',copies=1,mask='code_only',reprint_reason='【演示】重复测试来源核对')
    preview = step('nursing print binds original version',lambda:A.preview('05','nursing_print',printing))
    if preview:
        result = step('actual private nursing barcode HTML output',lambda:cmd('nursing_print',dict(printing,token=preview['token'])))
        if result:
            f['v9_nursing_output'] = result['name']
            from rehab.treatment_v9_records import download
            step('controlled print download rechecks original scope',lambda:download(result['name']))
            frappe.local.response.pop('filecontent',None)
            frappe.local.response.pop('type',None)
            switch(outsider)
            step('unrelated nurse cannot download source-bound output',lambda:denied(lambda:download(result['name'])))
            switch(nurse)
    switch(doctor)
    for menu in ('01','02','05'):
        step('real menu queue remains available '+menu,lambda menu=menu:A.queue(menu,{'patient':f['patient'],'scope':'visible'},1))
    f['v9_date'] = nowdate()
    f['v9_fixture_created_at'] = str(now_datetime())
    os.umask(0o077)
    path = O/'v9-treatment-fixture.json'
    path.write_text(json.dumps(f,ensure_ascii=False))
    path.chmod(0o600)
    (O/'v9-schedule-nursing-results.json').write_text(json.dumps(dict(checks=checks,failures=failures),ensure_ascii=False))
    print('RESULT',len(checks),'passed',len(failures),'failed',flush=True)
    if failures:
        raise SystemExit(1)
finally:
    frappe.db.rollback()
    frappe.destroy()
