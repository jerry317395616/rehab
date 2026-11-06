"""V9 real workflow acceptance on the isolated QA database only.

REAL_GATE_REJECTION checks retain the genuine unavailable CA boundary.
MOCK_CA_SOURCE uses an in-memory signed-order projection for ONE new, clearly
marked demo order. No signature fields, provider settings, or production gates
are written. Claim, identity, risk and start still call the native APIs, using
actual demo staff/shift/resource rows. End, interruption, amendments and exports
then run without that mock. The synthetic clinical inputs are NOT patient care.
"""
import json
import os
import traceback
from contextlib import contextmanager, ExitStack
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from time import sleep
from unittest.mock import patch
from uuid import uuid4

import frappe
import rehab
from frappe.utils import nowdate, now_datetime, add_days, get_datetime

O = Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(O/'v6-candidate')
frappe.init('test_rehab_outday_20261101')
frappe.connect()
checks, failures = [], []


def ok(value):
    assert value


def step(label, fn):
    try:
        value = fn()
        frappe.db.commit()
        checks.append(label)
        print('PASS', label, flush=True)
        return value
    except Exception:
        frappe.db.rollback()
        failures.append(label)
        traceback.print_exc()
        print('FAIL', label, flush=True)


def denied(fn, expected=None):
    name = 'v9_reject_'+uuid4().hex[:12]
    frappe.db.savepoint(name)
    try:
        fn()
    except (frappe.PermissionError, frappe.ValidationError, frappe.TimestampMismatchError) as error:
        frappe.db.rollback(save_point=name)
        frappe.clear_messages()
        if expected and expected not in str(error):raise AssertionError('Rejected at the wrong gate: '+str(error)) from error
        return True
    raise AssertionError('Expected a source, version, or workflow rejection')


def switch(user):
    frappe.set_user(user)
    frappe.local.session.data.csrf_token = 'isolated-v9-qa-only'


try:
    assert frappe.conf.db_name == 'test_rehab_outday_20261101'
    assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import treatment_v9_api as A, treatment_v9_store as S
    from rehab import clinical_v8_api as C, scheduling_api as T, execution_api as E
    from rehab import eligibility as G, interruption_api as I, treatment_v9_records as R
    from rehab import treatment_v9_files as F, onsite_api as Onsite
    from rehab.assessment_rules import digest
    from rehab.state import authorization_error, content_digest
    from rehab.patient_portal_rules import canonical
    from rehab.execution_history_rules import run_period

    f = json.loads((O/'v9-treatment-fixture.json').read_text())
    initial_fixture = json.loads(json.dumps(f))
    doctor = f['users']['doctor']['user']
    receiver = f['users']['receiver']['user']
    therapist = f['users']['therapist']['user']
    outsider = f['users']['outsider']['user']
    suffix = uuid4().hex[:8]
    cmd = lambda action, data, request=None: A.command(action, request or str(uuid4()), data)
    ccmd = lambda action, data: C.command(action, str(uuid4()), data)
    switch('Administrator')
    assert frappe.db.get_value('Patient', f['patient'], 'patient_name').startswith('【演示】')
    # Explicitly authorize only read access to the native encounter source.
    # This synthetic therapist must not gain physician/manager/nurse powers.
    visit_type = 'Inpatient Record' if f['encounter'].startswith('ip:') else 'Patient Encounter'
    reader_role = 'QA V9 Execution Source Reader'
    if not frappe.db.exists('Role',reader_role):frappe.get_doc(dict(doctype='Role',role_name=reader_role,desk_access=1)).insert(ignore_permissions=True)
    from frappe.permissions import add_permission
    if not frappe.db.exists('Custom DocPerm',{'parent':visit_type,'role':reader_role,'permlevel':0}):add_permission(visit_type,reader_role,0,'read')
    frappe.get_doc('User',therapist).add_roles(reader_role)
    for allowed,value in (('Patient',f['patient']),(visit_type,f['encounter'][3:])):
        if not frappe.db.exists('User Permission',{'user':therapist,'allow':allowed,'for_value':value}):
            frappe.get_doc(dict(doctype='User Permission',user=therapist,allow=allowed,for_value=value,apply_to_all_doctypes=1)).insert(ignore_permissions=True)
    frappe.db.commit();frappe.clear_cache(user=therapist)
    switch(therapist)
    from rehab.referral_api import visit as read_visit
    read_visit(f['patient'],f['encounter'])
    assert not set(frappe.get_roles()) & {'Rehab Physician','Physician','Rehab Manager','System Manager','Rehab Nurse'}
    switch('Administrator')
    control_patient=frappe.get_doc(dict(doctype='Patient',first_name='【演示】V9权限对照 '+suffix,
        sex=frappe.db.get_value('Patient',f['patient'],'sex'),status='Active')).insert(ignore_permissions=True)
    seed = frappe.get_doc('Rehab Order', f['v9_order'])
    # A separate project avoids changing existing demo protocol or TCM gates.
    project = frappe.copy_doc(frappe.get_doc('Therapy Type', seed.therapy_type))
    project.therapy_type = '【演示】V9执行接口验收 '+suffix
    project.item_code = 'QA-V9-EXEC-'+suffix
    project.item_name = project.therapy_type
    project.item = None
    project.is_billable = 0
    project.disabled = 0
    project.insert(ignore_permissions=True)
    room = frappe.get_doc(dict(doctype='Rehab Resource', resource_name='【演示】V9隔离接口场地 '+suffix,
        resource_type='Room', company=seed.company, department=seed.clinical_department,
        enabled=1, notes='【演示】仅工程验收，不是医院真实场地或资质证明')).insert(ignore_permissions=True)
    clock = now_datetime().replace(second=0,microsecond=0)
    assert 1 <= clock.hour < 23, 'Run during the QA site day; do not cross midnight'
    shift = frappe.get_doc(dict(doctype='Rehab Staff Shift', therapist=therapist, company=seed.company,
        department=seed.clinical_department, therapy_type=project.name, starts_at=clock-timedelta(hours=1),
        ends_at=clock+timedelta(hours=1), credential_reference='【演示】QA工程人员模拟资质，仅隔离环境',
        enabled=1)).insert(ignore_permissions=True)
    frappe.db.commit()
    switch(doctor)
    ctx = dict(patient=f['patient'], encounter=f['encounter'], episode=f['episode'])
    prescription = dict(schema='rehab-prescription-v1', duration_min=10, duration_max=30,
        period_kind='Calendar', period_days=1, period_limit=20, gap_minutes=0,
        weekdays=list(range(7)), equipment='Optional', risk=dict(disposition='Clear',
            assessed_at=str(clock-timedelta(hours=1)), checks=[dict(key='qa_source', label='【演示】工程风险核验', result='Clear', finding='')],
            precautions='【演示】不构成真实诊疗建议'))
    item = dict(kind='Treatment', care_setting=seed.care_setting, therapy_type=project.name,
        sessions=12, start_date=nowdate(), end_date=add_days(nowdate(), 7), order_term='Temporary',
        team=f['team'], execution_role='Rehab Therapist', clinical_reviewer=receiver,
        notes='【演示】V9独立执行接口验收；无真实CA；正例仅进程内模拟签署来源', prescription=prescription,
        overlap_reason='【演示】独立工程来源')
    order_draft = ccmd('order_save', dict(ctx, content=dict(title='【演示】V9执行验收 '+suffix, items=[item])))
    order_version = C.detail('04', order_draft['name'])['draft']
    order_preview = C.preview('04', 'duplicates', dict(name=order_version['name'], expected_modified=order_version['modified']))
    submitted = ccmd('order_submit', dict(name=order_version['name'], expected_modified=order_version['modified'], token=order_preview['token']))
    order_name = submitted['results'][0]['name']
    switch(receiver)
    original = C.detail('04', order_name)
    ccmd('order_review', dict(name=order_name, expected_modified=original['modified'], decision='accept', note='【演示】工程资料核验，未接CA'))
    frappe.db.commit()
    f['v9_execution_order'] = order_name
    f['v9_execution_project'] = project.name
    f['v9_execution_room'] = room.name
    f['v9_execution_shift'] = shift.name
    baseline_order = frappe.get_doc('Rehab Order', order_name).as_dict()
    assert baseline_order['status'] == 'Awaiting Signature' and not baseline_order['signature_verified']

    @contextmanager
    def mock_ca_source(test_clock=None):
        # Test-only dependency substitution. The provider is not implemented,
        # and neither its configuration nor any signed flag is persisted.
        signed = frappe._dict(dict(baseline_order))
        signed.update(status='Authorized', signature_verified=1, signature_provider='QA-MEMORY-MOCK-NOT-CA',
            signature_reference='QA-MEMORY-ONLY-'+suffix, signed_by=receiver,
            signed_at=baseline_order['reviewed_at'])
        if test_clock:
            # A bounded process-local clock makes a fifteen-minute synthetic
            # event testable without waiting or rewriting an immutable start.
            signed.update(submitted_at=test_clock-timedelta(minutes=3),reviewed_at=test_clock-timedelta(minutes=2),signed_at=test_clock-timedelta(minutes=1))
        assert signed.order_digest == content_digest(signed)
        original_auth, original_time = G.authorization_error, G.execution_time_error
        def auth(doc):
            return authorization_error(signed) if doc.name == order_name else original_auth(doc)
        def chronology(doc, execution_at=None):
            return original_time(signed, execution_at) if doc.name == order_name else original_time(doc, execution_at)
        with ExitStack() as stack:
            stack.enter_context(patch.object(G, 'authorization_error', auth))
            stack.enter_context(patch.object(G, 'execution_time_error', chronology))
            stack.enter_context(patch.object(G, 'require_signature_provider', lambda: None))
            if test_clock:
                for module in (T,Onsite,E):stack.enter_context(patch.object(module,'now_datetime',lambda:test_clock))
            yield
        persisted = frappe.get_doc('Rehab Order', order_name)
        assert persisted.status == 'Awaiting Signature' and not persisted.signature_verified
        assert not persisted.signature_reference and not persisted.signed_at

    def task_fixture(label, historical=False):
        switch(doctor)
        order = T._order(order_name)
        if label=='actual-interruption':
            # Scheduling is minute-granular. Wait for the next minute instead
            # of making the next planned slot overlap the real previous end.
            current=now_datetime();boundary=current.replace(second=0,microsecond=0)+timedelta(minutes=1)
            print('Preparing next nonoverlapping QA minute slot',flush=True)
            sleep(min(60,(boundary-current).total_seconds()+0.01))
        start = now_datetime().replace(second=0,microsecond=0)-(timedelta(days=1,minutes=25) if historical else timedelta(minutes=16 if label=='actual-end' else 0))
        doc = frappe.get_doc(dict(doctype=T.TASK, rehab_order=order_name, patient=order.patient,
            patient_name=order.patient_name, company=order.company, department=order.clinical_department,
            therapy_type=project.name, assigned_to=therapist, scheduled_by=doctor,
            starts_at=start, ends_at=start+timedelta(minutes=20), room=room.name, status='Scheduled',
            clinical_notes_snapshot=order.clinical_notes, notes='【演示】QA固定排程来源 '+label+'；不是排程优化验收证明',
            risk_acknowledged_by=doctor, risk_acknowledged_at=now_datetime(),
            request_key=digest(['v9-execution-fixture', suffix, label]), request_payload_digest=digest([suffix,label])))
        name = T._save(doc, 'schedule')['name']
        frappe.db.commit()
        switch(therapist)
        return name

    def modified(doctype, name):
        return str(frappe.db.get_value(doctype, name, 'modified'))

    def run(name):
        return E.by_task(frappe.get_doc(T.TASK, name))

    def native_start(name,test_clock=None):
        claim = dict(name=name, expected_modified=modified(T.TASK,name), patient=f['patient'],
            encounter_key=f['encounter'], episode=f['episode'], note='【演示】本人领取工程测试任务')
        step('REAL_GATE_REJECTION unsigned order prevents claim '+name, lambda: denied(lambda: cmd('execution_claim',claim),'有效签章'))
        with mock_ca_source(test_clock):
            claimed = step('MOCK_CA_SOURCE native personal claim '+name, lambda: cmd('execution_claim',claim))
        if not claimed:
            return None
        identity = dict(name=name, episode=f['episode'], expected_modified=modified(T.TASK,name),
            method='Manual', patient_id=f['patient'], patient_name=baseline_order['patient_name'],
            encounter=f['encounter'], task_id=name, episode_id=f['episode'], face_confirmed=1,
            note='【演示】工程场景核对，不是医院真实患者')
        step('REAL_GATE_REJECTION unsigned order prevents identity '+name, lambda: denied(lambda: cmd('execution_identity',identity),'有效签章'))
        with mock_ca_source(test_clock):
            identified = step('MOCK_CA_SOURCE native patient and visit identity '+name, lambda: cmd('execution_identity',identity))
            if not identified:
                return None
            risk = dict(name=name, episode=f['episode'], expected_modified=modified(T.TASK,name),
                identity_check=identified['check']['name'], keys=['qa_source'], onsite_clear=1)
            step('MOCK_CA_SOURCE incomplete risk cannot pass '+name, lambda: denied(lambda: cmd('execution_risk',dict(risk,keys=[]))))
            risked = step('MOCK_CA_SOURCE native explicit risk checklist '+name, lambda: cmd('execution_risk',risk))
        if not risked:
            return None
        start = dict(name=name, episode=f['episode'], expected_modified=modified(T.TASK,name),
            identity_check=identified['check']['name'], risk_check=risked['check']['name'],
            actual_location='【演示】隔离接口场地', location_confirmed=1)
        step('REAL_GATE_REJECTION unsigned order still prevents start '+name, lambda: denied(lambda: cmd('execution_start',start),'有效签章'))
        key = str(uuid4())
        with mock_ca_source(test_clock):
            started = step('MOCK_CA_SOURCE native actual start '+name, lambda: cmd('execution_start',start,key))
        if started:
            step('saved start replay retains exact original time '+name,
                lambda: ok(cmd('execution_start',start,key)['execution']['actual_start'] == started['execution']['actual_start']))
            step('REAL_GATE_REJECTION original order still has no CA evidence '+name,
                lambda: ok(not frappe.db.get_value('Rehab Order',order_name,'signature_verified')))
        return started

    ended_task = task_fixture('actual-end')
    f['v9_ended_task'] = ended_task
    started = native_start(ended_task,now_datetime()-timedelta(minutes=15))
    ended = None
    if started:
        initial_run = run(ended_task)
        observed = step('real process observation appends original actor fact', lambda: cmd('execution_observe',
            dict(name=ended_task, expected_modified=str(initial_run.modified), content='【演示】工程过程观察，无真实治疗')))
        switch(outsider)
        step('unrelated clinician cannot observe another execution', lambda: denied(lambda: cmd('execution_observe',
            dict(name=ended_task, expected_modified=str(initial_run.modified), content='【演示】禁止代记'))))
        switch(therapist)
        draft = step('incomplete private end draft persists without ending', lambda: cmd('execution_draft_save',
            dict(name=ended_task, expected_modified=str(run(ended_task).modified), form_kind='End', content_json={'time_mode':'Now','result':'【演示】未完成草稿'})))
        if draft:
            payload = dict(name=ended_task, expected_modified=str(run(ended_task).modified), draft_revision=draft['draft']['name'],
                amount='1', unit='次', result='【演示】工程结束事实，开始使用隔离进程模拟时钟', reaction='【演示】无临床判断',
                time_mode='Now', actual_end='', entry_reason='')
            step('missing dose blocks final end while draft remains', lambda: denied(lambda: cmd('execution_finish',dict(payload,amount=''))))
            step('invalid final end does not consume private draft', lambda: ok(E.get_execution(ended_task)['draft']['status']=='Saved' and run(ended_task).status=='Running'))
            key = str(uuid4())
            ended = step('real API saves actual end after mock source removed', lambda: cmd('execution_finish',payload,key))
            if ended:
                step('same end request recovers exact saved fact', lambda: ok(cmd('execution_finish',payload,key)['execution']==ended['execution']))
                fee = ended.get('fee_intent')
                if fee:
                    step('actual end creates one separate local fee verification intent', lambda: ok(frappe.db.count(S.RECORD,{'kind':'FeeIntent','source_name':ended_task})==1))
                    step('end retry reuses the exact local fee intent', lambda: ok(cmd('execution_finish',payload,key)['fee_intent']['name']==fee['name']))
                    step('fee intent is not an invoice or HIS success receipt', lambda: ok(not fee['content']['invoice'] and not fee['content']['his_receipt'] and not fee['content']['billed'] and not fee['content']['sent'] and not fee['content']['signature_verified']))
                    step('fee intent freezes actual execution quantity and digest',lambda:ok(fee['content']['amount']==str(run(ended_task).amount) and fee['content']['end_digest']==run(ended_task).end_request_digest and fee['content']['amount_source']=='Actual Execution'))
                    step('fee intent cannot overwrite the frozen source amount',lambda:denied(lambda:S.edit(S.read(fee['name']),fee['modified'],dict(fee['content'],amount='999'))))
                else:
                    step('actual end must expose local fee verification intent',lambda:ok(False))
                step('same end request cannot alter submitted amount', lambda: denied(lambda: cmd('execution_finish',dict(payload,amount='2'),key)))
                step('another request cannot overwrite ended facts', lambda: denied(lambda: cmd('execution_finish',payload)))
                step('ended source has canonical actual history', lambda: run_period(frappe.get_doc(T.TASK,ended_task).as_dict(),run(ended_task).as_dict(),now_datetime()))
                step('ended is not completed signed or billed', lambda: ok(run(ended_task).status=='Ended' and frappe.db.get_value(T.TASK,ended_task,'status')=='Accepted' and not ended['billing_created']))
                step('staff cannot claim patient signature', lambda: denied(lambda: cmd('execution_patient_confirm',dict(name=ended_task,status='Confirmed',reason='【演示】禁止代确认'))))
                step('staff may truthfully record inability to confirm', lambda: cmd('execution_patient_confirm',dict(name=ended_task,status='Unable',reason='【演示】隔离工程不存在真实患者签字')))
                step('actual signature request reports unavailable provider', lambda: ok(not cmd('execution_signature_request',dict(name=ended_task))['verified']))
                def immutable_run():
                    doc = run(ended_task);doc.amount = 999
                    doc.save(ignore_permissions=True)
                step('original execution cannot be edited even with permission override', lambda: denied(immutable_run))

    interrupted_task = task_fixture('actual-interruption')
    f['v9_interrupted_task'] = interrupted_task
    interrupted_start = native_start(interrupted_task)
    interruption = None
    if interrupted_start:
        raw = dict(receiver=receiver, reason='【演示】工程中断原因', handling='【演示】保留部分事实并交负责医师',
            amount='0', unit='次', result='【演示】实际中断事实', reaction='【演示】工程反应记录', time_mode='Now')
        draft = step('independent interrupt draft leaves execution running', lambda: cmd('interrupt_save',dict(name=interrupted_task,
            expected_modified=str(run(interrupted_task).modified), content=raw)))
        if draft:
            step('another window cannot silently create a competing interrupt draft', lambda: denied(lambda: cmd('interrupt_save',dict(name=interrupted_task,
                expected_modified=str(run(interrupted_task).modified), content=raw))))
            step('submission cannot ignore a saved private interrupt draft', lambda: denied(lambda: cmd('interrupt_submit',dict(raw,name=interrupted_task,
                expected_modified=str(run(interrupted_task).modified)))))
            raw['handling'] = '【演示】更新本人现场处理草稿'
            updated = step('interrupt draft edits require current private version', lambda: cmd('interrupt_save',dict(name=interrupted_task,
                expected_modified=str(run(interrupted_task).modified), draft_name=draft['name'],draft_modified=draft['modified'],content=raw)))
            if updated:
                final = dict(raw,name=interrupted_task,expected_modified=str(run(interrupted_task).modified),draft_name=updated['name'],draft_modified=updated['modified'])
                step('stale interrupt draft blocks before ending actual run', lambda: denied(lambda: cmd('interrupt_submit',dict(final,draft_modified=draft['modified']))))
                step('stale interrupt draft leaves run running', lambda: ok(run(interrupted_task).status=='Running'))
                step('interrupt draft cannot be used for another task', lambda: denied(lambda: cmd('interrupt_submit',dict(final,name=ended_task))))
                switch(outsider)
                step('unrelated clinician cannot read private interrupt draft', lambda: denied(lambda: S.read(updated['name'])))
                switch(therapist)
                key = str(uuid4())
                interruption = step('real interrupted zero dose and handoff save atomically', lambda: cmd('interrupt_submit',final,key))
                if interruption:
                    f['v9_interrupt_draft'] = updated['name']
                    fee=interruption.get('fee_intent')
                    step('partial interrupted dose has one pending-review local fee intent',lambda:ok(fee and fee['status']=='Pending Review' and frappe.db.count(S.RECORD,{'kind':'FeeIntent','source_name':interrupted_task})==1))
                    step('submitted interrupt draft retained and completed', lambda: ok(S.read(updated['name']).status=='Completed' and S.read(updated['name']).content_digest==digest(raw)))
                    step('completed interrupt draft no longer restores as pending', lambda: ok(A.detail('04',interrupted_task)['interrupt_draft'] is None))
                    step('same interrupted request preserves original handoff', lambda: ok(cmd('interrupt_submit',final,key)['handoff']['name']==interruption['handoff']['name']))
                    step('interrupted actual history remains consistent', lambda: run_period(frappe.get_doc(T.TASK,interrupted_task).as_dict(),run(interrupted_task).as_dict(),now_datetime()))
                    step('therapist cannot accept for clinical recipient', lambda: denied(lambda: cmd('interrupt_receive',dict(name=interrupted_task,acknowledged=1))))
                    switch(receiver)
                    step('actual responsible physician receives original interruption', lambda: cmd('interrupt_receive',dict(name=interrupted_task,acknowledged=1)))
                    review = step('actual physician independently holds further treatment', lambda: cmd('interrupt_review',dict(name=interrupted_task,
                        decision='Hold',content='【演示】保留中断事实，尚不允许补做',expected_review='',acknowledged=1)))
                    if review:
                        switch(doctor)
                        step('review hold cannot create new makeup treatment', lambda: denied(lambda: cmd('interrupt_makeup',dict(name=interrupted_task,
                            review_event=review['event']['name'],content='【演示】不应允许补做',rehab_order=order_name,assigned_to=therapist,
                            starts_at=str(now_datetime()+timedelta(hours=1)),ends_at=str(now_datetime()+timedelta(hours=1,minutes=20)),room=room.name,risk_acknowledged=1))))
                        step('planner may separately append actual followup handling', lambda: cmd('interrupt_save_handling',dict(name=interrupted_task,
                            review_event=review['event']['name'],content='【演示】已核对原中断并保留待评估范围')))
                    switch(therapist)

    late_task = task_fixture('historical-supplement', historical=True)
    f['v9_late_task'] = late_task
    actual = now_datetime()-timedelta(days=1,minutes=20)
    late_data = dict(name=late_task,expected_modified=modified(T.TASK,late_task),episode=f['episode'],
        actual_start=str(actual),actual_end=str(actual+timedelta(minutes=10)),amount='1',unit='次',
        result='【演示】历史工程记录，未声称现场核验',reaction='【演示】历史事实',entry_reason='【演示】隔离跨日补录流程验收',reviewer=receiver)
    step('supplement cannot use future actual end', lambda: denied(lambda: cmd('execution_supplement',dict(late_data,actual_end=str(now_datetime()+timedelta(days=1))))))
    step('supplement requires actual entry reason', lambda: denied(lambda: cmd('execution_supplement',dict(late_data,entry_reason=''))))
    late = step('actual independent late entry creates pending review only', lambda: cmd('execution_supplement',late_data))
    if late:
        f['v9_late_entry'] = late['name']
        step('late entry never fabricates online execution or verification', lambda: ok(not run(late_task) and not late['content']['online_identity_verified'] and not late['content']['online_risk_verified'] and not late['content']['signature_verified']))
        step('duplicate late entry cannot create another active version', lambda: denied(lambda: cmd('execution_supplement',late_data)))
        switch(outsider)
        step('unrelated clinician cannot open late entry', lambda: denied(lambda: A.detail('06',late['name'])))
        switch(receiver)
        step('named reviewer can read narrow original late-entry source', lambda: ok(A.detail('06',late['name'])['task']['name']==late_task))
        pv = A.preview('06','revision',dict(name=late['name']))
        returned = step('actual assigned reviewer returns late entry', lambda: cmd('record_revision_review',dict(name=late['name'],
            expected_modified=modified(S.RECORD,late['name']),decision='return',note='【演示】请补充实际事实',token=pv['token'])))
        switch(therapist)
        if returned:
            late2 = step('returned late entry produces linked new version', lambda: cmd('execution_supplement',dict(late_data,result='【演示】补充后的独立实际事实')))
            if late2:
                f['v9_late_entry'] = late2['name']
                step('late entry retains prior returned version', lambda: ok(late2['previous_record']==late['name'] and late2['root_record']==late['root_record'] and late2['revision']==late['revision']+1 and S.read(late['name']).status=='Returned'))

    if ended:
        original_end = E.public(run(ended_task))
        change = dict(reason='【演示】核对实际量写入错误',facts='【演示】原1次保留',occurred_at=str(run(ended_task).actual_end),
            supplement='【演示】新增更正说明',correct_amount=True,amount='2',unit='次')
        amendment = step('actual amendment draft retains original execution snapshot', lambda: cmd('record_revision_save',dict(task=ended_task,content=change)))
        if amendment:
            f['v9_record_amendment'] = amendment['name']
            preview = A.preview('06','revision',dict(name=amendment['name']))
            params = dict(name=amendment['name'],expected_modified=amendment['modified'],reviewer=receiver,token=preview['token'])
            step('amendment rejects altered source preview token', lambda: denied(lambda: cmd('record_revision_submit',dict(params,token='stale'))))
            sent = step('actual amendment submit awaits separate reviewer', lambda: cmd('record_revision_submit',params))
            if sent:
                step('author cannot independently approve own amendment', lambda: denied(lambda: cmd('record_revision_review',dict(name=sent['name'],expected_modified=sent['modified'],decision='approve',note='【演示】禁止自审',token=preview['token']))))
                switch(receiver)
                step('assigned reviewer reads exact original amendment source', lambda: ok(A.detail('06',sent['name'])['task']['name']==ended_task))
                review_preview = A.preview('06','revision',dict(name=sent['name']))
                reviewed = step('actual independent amendment review keeps signature pending', lambda: cmd('record_revision_review',dict(name=sent['name'],expected_modified=modified(S.RECORD,sent['name']),decision='approve',note='【演示】独立复核工程资料',token=review_preview['token'])))
                if reviewed:
                    step('review is not a signed or billable correction', lambda: ok(reviewed['status']=='Pending Signature' and reviewed['content']['billing_review']=='Required' and not reviewed['content']['signature_verified']))
                    step('revision cannot invent a CA success receipt', lambda: ok(not cmd('record_signature_request',dict(name=reviewed['name'],expected_modified=reviewed['modified']))['verified']))
                switch(therapist)
                step('review never overwrites original actual fact', lambda: ok(E.public(run(ended_task))==original_end))
                step('submitted amendment cannot be overwritten', lambda: denied(lambda: cmd('record_revision_save',dict(task=ended_task,name=amendment['name'],expected_modified=modified(S.RECORD,amendment['name']),content=change))))

    switch('Administrator')
    filters = dict(patient=f['patient'],encounter=f['encounter'],patient_episode=f['episode'],therapy_type=project.name,
        starts_on=nowdate(),ends_on=nowdate(),time_basis='actual',view='all')
    ledger = step('actual-date ledger reads ended and interrupted sources', lambda: A.queue('06',filters,1))
    if ended and ledger:
        step('ledger includes precise actual execution source', lambda: ok(any(row['name']==ended_task and row['status']=='Ended' for row in ledger['rows'])))
    if interruption:
        incomplete = step('incomplete ledger contains genuine interrupted reason', lambda: A.queue('06',dict(filters,view='incomplete'),1))
        if incomplete:
            step('incomplete ledger excludes ended record', lambda: ok(any(r['name']==interrupted_task for r in incomplete['rows']) and not any(r['name']==ended_task for r in incomplete['rows'])))
    export_data = dict(filters=filters,fields=['task','patient','patient_name','actual_start','actual_end','amount','unit','status','reason'],mask='code_only',purpose='【演示】隔离工程执行台账验收')
    if ledger and ledger['total']:
        switch(therapist)
        granted = bool(frappe.has_permission('Patient','export',doc=f['patient']) and frappe.has_permission(visit_type,'export',doc=f['encounter'][3:]))
        if granted:
            step('export preview honors actual native export permission without creating output',lambda:ok(A.preview('06','export',export_data)['total']==ledger['total']))
        else:
            step('missing native export permission blocks output preview',lambda:denied(lambda:A.preview('06','export',export_data),'导出权限'))
        export_actor=therapist if granted else 'Administrator'
        switch(export_actor)
        preview = step('authorized export freezes current actual source versions', lambda: A.preview('06','export',export_data))
        if preview:
            step('tampered export token creates no output', lambda: denied(lambda: cmd('record_export',dict(export_data,token='stale'))))
            exported = step('actual private masked CSV is generated', lambda: cmd('record_export',dict(export_data,token=preview['token'])))
            if exported:
                f['v9_execution_output'] = exported['name']
                output = S.read(exported['name']);body = json.loads(output.content_json)
                private = frappe.get_doc('File',body['file'])
                step('CSV File stays private and source-bound', lambda: ok(private.is_private and private.attached_to_doctype==S.RECORD and private.attached_to_name==output.name))
                step('source-bound download rechecks original authorization', lambda: R.download(output.name))
                content = frappe.local.response.pop('filecontent',b'')
                frappe.local.response.pop('type',None)
                if isinstance(content,bytes):content=content.decode('utf-8-sig')
                step('CSV contains requested units and masks patient name', lambda: ok('单位' in content and '已隐去姓名' in content and baseline_order['patient_name'] not in content))
                step('generic File read permission is withheld', lambda: ok(F.permission(private) is False))
                def mutate_file(field,value):
                    doc=frappe.get_doc('File',private.name);setattr(doc,field,value);doc.save(ignore_permissions=True)
                step('private output cannot be made public', lambda: denied(lambda: mutate_file('is_private',0)))
                step('private output cannot detach from source', lambda: denied(lambda: mutate_file('attached_to_name',None)))
                def clone_file():
                    frappe.get_doc(dict(doctype='File',file_name='qa-clone.csv',file_url=private.file_url,is_private=1)).insert(ignore_permissions=True)
                step('private output cannot gain unguarded duplicate File', lambda: denied(clone_file))
                def raw_path():
                    with patch.object(frappe.local,'request',SimpleNamespace(path=private.file_url),create=True):F.guard()
                step('raw private path is blocked even for output author', lambda: denied(raw_path))
                if export_actor==therapist:
                    def revoked_source_download():
                        switch('Administrator')
                        permission_name=frappe.db.get_value('User Permission',{'user':therapist,'allow':'Patient','for_value':f['patient']},'name')
                        assert permission_name
                        permission=frappe.get_doc('User Permission',permission_name)
                        try:
                            permission.for_value=control_patient.name;permission.save(ignore_permissions=True)
                            frappe.db.commit();frappe.clear_cache(user=therapist);switch(therapist)
                            return denied(lambda:R.download(output.name))
                        finally:
                            switch('Administrator')
                            permission=frappe.get_doc('User Permission',permission_name)
                            permission.for_value=f['patient'];permission.save(ignore_permissions=True)
                            frappe.db.commit();frappe.clear_cache(user=therapist);switch(therapist)
                    step('same output author loses download after real patient source permission changes',revoked_source_download)
                    step('source restoration permits controlled download again',lambda:R.download(output.name))
                    frappe.local.response.pop('filecontent',None);frappe.local.response.pop('type',None)
                switch(receiver)
                step('another source-authorized clinician cannot download private output', lambda: denied(lambda:R.download(output.name)))
                switch(outsider)
                step('unrelated clinician cannot download private output', lambda: denied(lambda:R.download(output.name)))
                switch('Administrator')
        if interruption:
            selective = dict(export_data,filters=dict(filters,view='incomplete',reason='【演示】工程中断原因'))
            step('incomplete export honors both view and reason', lambda: ok(A.preview('06','export',selective)['total']==1))
    switch('Administrator')
    step('REAL_GATE_REJECTION no test persisted a fake CA signature', lambda: ok(not frappe.db.get_value('Rehab Order',order_name,'signature_verified') and G.order_readiness(frappe.get_doc('Rehab Order',order_name))['effective'] is False))
    f['v9_execution_qa_at'] = str(now_datetime())
    f['v9_execution_qa_source'] = 'MOCK_CA_SOURCE: in-memory signature source only; real CA remains unavailable; all inputs synthetic'
    os.umask(0o077)
    path = O/'v9-treatment-fixture.json'
    current_fixture=json.loads(path.read_text())
    current_fixture.update({key:value for key,value in f.items() if key not in initial_fixture or initial_fixture[key]!=value})
    path.write_text(json.dumps(current_fixture,ensure_ascii=False,default=str));path.chmod(0o600)
    (O/'v9-execution-records-results.json').write_text(json.dumps(dict(checks=checks,failures=failures,
        boundaries={'real_ca':'unavailable; real gate rejects','mock':'in-memory source for this isolated demo order only',
                    'actual_clinical_care':False,'persisted_signature':False,
                    'test_clock':'first task claim/check/start uses process-local fifteen-minute earlier clock; actual end uses server time'}),ensure_ascii=False))
    print('RESULT',len(checks),'passed',len(failures),'failed',flush=True)
    if failures:raise SystemExit(1)
finally:
    frappe.db.rollback()
    frappe.destroy()
