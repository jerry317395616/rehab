"""Real V9 successful scheduling acceptance, only in the isolated QA database.

Creates its own clearly marked project, clinician, room, reviewed qualification,
shifts, two source episodes and orders. It does not alter prior browser tasks,
appointments, CA signatures or clinical execution gates. No solver mocking.
"""
import json
import os
import subprocess
import sys
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import frappe
import rehab
from frappe.utils import get_datetime, now_datetime, nowdate, add_days

O = Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(O/'v6-candidate')
frappe.init('test_rehab_outday_20261101')
frappe.connect()
checks, failures, made = [], [], {}


def switch(user):
    frappe.set_user(user)
    frappe.local.session.data.csrf_token = 'isolated-v9-qa-only'


def check(label, value=True):
    assert value, label
    checks.append(label)
    print('PASS', label, flush=True)


def denied(fn):
    marker = 'deny_'+uuid4().hex[:12]
    frappe.db.savepoint(marker)
    try:
        fn()
    except (frappe.ValidationError, frappe.PermissionError):
        frappe.db.rollback(save_point=marker)
        frappe.clear_messages()
        return True
    raise AssertionError('Expected a controlled rejection')


if len(sys.argv) == 4 and sys.argv[1] == '--race-worker':
    # Separate Frappe processes/connections, two actual planner identities.
    try:
        assert frappe.conf.db_name == 'test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
        path = Path(sys.argv[2]).resolve()
        assert path.parent == O and path.name.startswith('v9-schedule-race-')
        payload = json.loads(path.read_text())
        assert payload['prefix'].startswith('QA-V9-SCHEDULE-SUCCESS-')
        index = int(sys.argv[3])
        assert index in (0,1)
        from rehab import treatment_v9_api as RaceAPI
        switch(payload['actors'][index])
        while time.time() < payload['go']:
            time.sleep(0.05)
        try:
            result = RaceAPI.command('schedule_save',payload['requests'][index],payload['data'])
            frappe.db.commit()
            response = dict(successful=result['successful'],failed=result['failed'],name=result['name'])
        except frappe.ValidationError as error:
            # Native NOWAIT/deadlock protection can reject the concurrent request
            # before a receipt is persisted. Record this distinct result honestly.
            if not any(s in str(error) for s in ('排程资源正在由其他请求更新','当前记录正被其他操作处理')):
                raise
            frappe.db.rollback()
            response = dict(successful=0,failed=0,contention_rejected=True)
        print(json.dumps(response),flush=True)
    finally:
        frappe.destroy()
    raise SystemExit(0)


try:
    assert frappe.conf.db_name == 'test_rehab_outday_20261101'
    assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import treatment_v9_api as A, treatment_v9_store as S
    from rehab import clinical_v8_api as C, admin_api as Admin, scheduling_api as N
    from rehab import patient_episode_api as Episodes, schedule_change_api as Changes
    from rehab import nursing_api as Nursing, eligibility
    from rehab.optimization_input import risk_digest

    f = json.loads((O/'v9-treatment-fixture.json').read_text())
    assert f['prefix'].startswith('QA-V9-TREATMENT-')
    doctor = f['users']['doctor']['user']
    receiver = f['users']['receiver']['user']
    suffix = uuid4().hex[:8]
    cmd = lambda action, data, request=None: A.command(action, request or str(uuid4()), data)
    ccmd = lambda action, data: C.command(action, str(uuid4()), data)
    baseline = {name: str(frappe.db.get_value(N.TASK, name, 'modified'))
                for name in (f['v9_task'], f['v9_browser_task'])}
    switch('Administrator')
    assert frappe.db.get_value('Patient', f['patient'], 'patient_name').startswith('【演示】')
    seed = frappe.get_doc('Rehab Order', f['v9_order'])
    therapist = 'qa_v9_schedule_'+suffix+'@example.invalid'
    frappe.get_doc(dict(doctype='User', email=therapist, first_name='【演示】V9排程成功核验员 '+suffix,
        enabled=1, user_type='System User', send_welcome_email=0,
        roles=[dict(role=r) for r in ('Rehab Therapist','Healthcare User') if frappe.db.exists('Role',r)])).insert(ignore_permissions=True)
    project = frappe.copy_doc(frappe.get_doc('Therapy Type', seed.therapy_type))
    project.therapy_type = '【演示】V9排程成功验收 '+suffix
    project.item_code = 'QA-V9-SCHEDULE-ITEM-'+suffix
    project.item_name = project.therapy_type
    project.item = None
    project.disabled = 0
    project.insert(ignore_permissions=True)
    room = frappe.get_doc(dict(doctype='Rehab Resource', resource_name='【演示】V9独立排程场地 '+suffix,
        resource_type='Room', company=seed.company, department=seed.clinical_department,
        enabled=1, notes='【演示】隔离工程验收；不是医院实际服务场地')).insert(ignore_permissions=True)
    anchor = get_datetime(add_days(nowdate(), 1)).replace(hour=8)
    shifts = []
    for index in range(7):
        begin = anchor+timedelta(days=index)
        shift = frappe.get_doc(dict(doctype='Rehab Staff Shift', therapist=therapist, company=seed.company,
            department=seed.clinical_department, therapy_type=project.name, starts_at=begin,
            ends_at=begin.replace(hour=18), enabled=1,
            credential_reference='【演示】V9隔离排程核验班次；不构成真实医院资质')).insert(ignore_permissions=True)
        shifts.append(shift.name)
        assert shift.verified_by == 'Administrator'
    frappe.db.commit()
    frappe.clear_cache()
    made.update(prefix='QA-V9-SCHEDULE-SUCCESS-'+suffix, patient=f['patient'], encounter=f['encounter'],
                therapist=therapist, project=project.name, room=room.name, shifts=shifts)

    switch(doctor)
    qualification_data = dict(title='【演示】V9排程工程资质 '+suffix, company=seed.company,
        department=seed.clinical_department, staff=therapist, therapy_type=project.name,
        valid_from=str(anchor), valid_to=str(anchor+timedelta(days=7)), reviewer=receiver,
        evidence_reference='【演示】隔离环境工程核验材料，不是工作人员真实执业证明')
    q = Admin.command('01', 'qualification', 'save', str(uuid4()), data=qualification_data)
    q = Admin.command('01', 'qualification', 'submit', str(uuid4()), name=q['name'], expected_version=q['version'])
    switch(receiver)
    q = Admin.command('01', 'qualification', 'approve', str(uuid4()), name=q['name'], expected_version=q['version'],
                      extra=dict(reason='【演示】另一临床角色本人核验工程资料，不作真实执业授权'))
    switch('Administrator')
    q = Admin.command('01', 'qualification', 'activate', str(uuid4()), name=q['name'], expected_version=q['version'])
    switch(doctor)
    check('independently reviewed demonstration qualification and verified shifts are active',
          q['status']=='Active' and q['result']['reviewed_by']==receiver)
    made['qualification'] = q['name']
    frappe.db.commit()

    episodes = [Episodes.create_episode(f['patient'], f['encounter'], '【演示】V9工程排程分层 '+suffix+' '+x,
                str(uuid4()))['episode']['name'] for x in ('甲', '乙')]
    made['episodes'] = episodes
    prescription = dict(schema='rehab-prescription-v1', duration_min=10, duration_max=30,
        period_kind='Calendar', period_days=1, period_limit=20, gap_minutes=0, weekdays=list(range(7)),
        equipment='Optional', risk=dict(disposition='Clear', assessed_at=str(now_datetime()),
            checks=[dict(key='qa_source', label='【演示】工程核验风险来源', result='Clear', finding='')],
            precautions='【演示】无真实CA，不得实际治疗或收费'))

    def new_order(episode):
        switch(doctor)
        item = dict(kind='Treatment', care_setting=seed.care_setting, therapy_type=project.name,
            sessions=20, start_date=str(anchor.date()), end_date=str((anchor+timedelta(days=6)).date()),
            order_term='Temporary', team=f['team'], execution_role='Rehab Therapist', clinical_reviewer=receiver,
            notes='【演示】V9独立排程验收，无CA不得执行', prescription=prescription,
            overlap_reason='【演示】同患者另一工程来源，须以明确疗程过滤')
        draft = ccmd('order_save', dict(patient=f['patient'], encounter=f['encounter'], episode=episode,
                      content=dict(title='【演示】V9排程医嘱 '+suffix, items=[item])))
        value = C.detail('04', draft['name'])['draft']
        preview = C.preview('04', 'duplicates', dict(name=value['name'], expected_modified=value['modified']))
        submitted = ccmd('order_submit', dict(name=value['name'], expected_modified=value['modified'], token=preview['token']))
        name = submitted['results'][0]['name']
        switch(receiver)
        native = C.detail('04', name)
        ccmd('order_review', dict(name=name, expected_modified=native['modified'], decision='accept', note='【演示】工程临床确认；CA仍未连接'))
        switch(doctor)
        return name

    orders = [new_order(episode) for episode in episodes]
    made['orders'] = orders
    check('two new orders have separate explicit episode source links', all(
        Episodes.selected_sources(ep, f['patient'], f['encounter'])['sources']['orders']==[order]
        for ep, order in zip(episodes, orders)))
    check('clinical review permits planning without fabricating authorization', all(
        frappe.db.get_value('Rehab Order', o, ['status', 'signature_verified']) == ('Awaiting Signature', 0)
        for o in orders))
    frappe.db.commit()

    def row(start, order=None):
        return dict(rehab_order=order or orders[0], assigned_to=therapist, room=room.name,
                    starts_at=str(start), ends_at=str(start+timedelta(minutes=20)))

    def free(day, order=None, exclude=()):
        for minute in range(8*60, 17*60, 30):
            begin = (anchor+timedelta(days=day)).replace(hour=minute//60, minute=minute%60)
            if any(begin < end and begin+timedelta(minutes=20) > start for start, end in exclude):
                continue
            candidate = row(begin, order)
            result = A.preview('01', 'schedule_slot', dict(row=candidate))
            if result['ready']==1:
                return candidate
        raise AssertionError('No truly free synthetic patient slot in the bounded QA window')

    def task_names(order):
        return set(frappe.get_all(N.TASK, filters={'rehab_order':order}, pluck='name'))

    manual = free(0)
    body = dict(rows=[manual], risk_acknowledged=1, reason='【演示】真实资源校验后手工排程')
    request = str(uuid4())
    before = task_names(orders[0])
    result = cmd('schedule_save', body, request)
    check('manual save passes real credential shift resource prescription gates', result['successful']==1 and result['failed']==0)
    manual_task = result['rows'][0]['task']
    check('manual receipt refers to an actual new native task', task_names(orders[0])-before=={manual_task})
    repeated = cmd('schedule_save', body, request)
    check('same outer request returns the original batch and creates no duplicate task', repeated['name']==result['name'] and task_names(orders[0])==before|{manual_task})
    conflict = cmd('schedule_save', body)
    check('new request for an actually occupied slot cannot save', conflict['successful']==0 and conflict['failed']==1 and task_names(orders[0])==before|{manual_task})
    check('failed conflict keeps an auditable reason', bool(conflict['rows'][0].get('reason')))
    made['manual_task'] = manual_task
    frappe.db.commit()

    # Find the same actually free time on three future dates, then occupy only the third.
    occurrence = None
    for minute in range(8*60, 17*60, 30):
        first = (anchor+timedelta(days=1)).replace(hour=minute//60, minute=minute%60)
        proposal = dict(row=row(first), repeat=dict(count=3, interval_days=1))
        if A.preview('01', 'schedule_candidates', proposal)['ready']==3:
            occurrence = proposal
            break
    assert occurrence, 'No common three-day QA recurrence found'
    blocker = cmd('schedule_save', dict(rows=[row(get_datetime(occurrence['row']['starts_at'])+timedelta(days=2))],
                  risk_acknowledged=1, reason='【演示】第三次周期已有真实预约占用'))
    assert blocker['successful']==1
    preview = A.preview('01', 'schedule_candidates', occurrence)
    check('each recurrence previews its own actual day and conflict', preview['total']==3 and preview['ready']==2 and not preview['rows'][2]['ok'])
    before = task_names(orders[0])
    recurrence = cmd('schedule_save', dict(occurrence, risk_acknowledged=1, reason='【演示】逐次确认周期，第三次冲突必须单独失败'))
    check('recurrence saves exactly two successes and retains one failed occurrence', recurrence['status']=='Partial' and recurrence['successful']==2 and recurrence['failed']==1 and len(task_names(orders[0])-before)==2)
    made['recurrence_batch'] = recurrence['name']
    made['blocker_task'] = blocker['rows'][0]['task']
    frappe.db.commit()

    smart_day = str((anchor+timedelta(days=4)).date())
    policy = dict(starts_on=smart_day, ends_on=smart_day, daily_start='08:00', daily_end='18:00',
                  weekdays=list(range(7)), mode='Earliest', grid=10, seconds=5)
    request_row = dict(rehab_order=orders[0], count=1, duration=20, priority=1, assignment_mode='Individual',
        therapist=therapist, rooms=[room.name], equipment=[], need_equipment=0, daily_limit=5,
        gap_days=0, gap_minutes=0, risk_digest=risk_digest(N._order(orders[0])), risk_acknowledged=1)
    before = task_names(orders[0])
    unavailable = cmd('schedule_generate', dict(requests=[request_row], policy=dict(policy,daily_start='19:00',daily_end='20:00')))
    check('real solver retains no-available-shift result without fabricated reservation', unavailable['status']=='Failed' and not unavailable['assignments'] and task_names(orders[0])==before)
    candidate = cmd('schedule_generate', dict(requests=[request_row], policy=policy))
    check('real smart candidate is feasible and reserves no native task', candidate['status']=='Ready' and len(candidate['assignments'])==1 and candidate['reservation_created'] is False and task_names(orders[0])==before)
    check('candidate can still pass an actual independent slot preview', A.preview('01','schedule_slot',dict(row=candidate['assignments'][0]))['ready']==1)
    applied = cmd('schedule_apply', dict(name=candidate['name'], expected_modified=candidate['modified'], risk_acknowledged=1,
                  selected=[0], reason='【演示】明确选择真实优化候选后办理', soft_reason='【演示】使用尽早偏好，未放开硬门禁'))
    check('smart apply creates exactly the selected native task after revalidation', applied['successful']==1 and len(task_names(orders[0])-before)==1)
    check('applied candidate retains original solver basis and explicit operator preference', A.detail('01', candidate['name'])['record']['status']=='Completed' and applied['content']['soft_policy']['mode']=='Earliest' and not applied['content']['hard_rules_overridden'])
    made.update(smart_candidate=candidate['name'], smart_batch=applied['name'], smart_task=applied['rows'][0]['task'])
    frappe.db.commit()

    # Real impact tokens bind versions and notification recipients, with no external delivery claim.
    targets = [manual_task, recurrence['rows'][0]['task']]
    changes = []
    for task in targets:
        current = N._read(task)
        new = free((get_datetime(current.starts_at).date()-anchor.date()).days)
        changes.append(dict(name=task, expected_modified=str(current.modified), episode=episodes[0],
                            starts_at=new['starts_at'], ends_at=new['ends_at'], room=room.name))
    preview = A.preview('01','schedule_adjust',dict(rows=changes))
    assert preview['ready']==2, 'Both new impacts must actually be valid'
    check('batch impact preview contains real recipients and original booking scope', all(
        r['result']['preview_token'] and r['result']['targets'] and r['result']['source_task']==r['row']['name'] for r in preview['rows']))
    missing = cmd('schedule_adjust',dict(rows=changes,risk_acknowledged=1,acknowledged=1,targets_confirmed=1,reason='【演示】拒绝遗漏影响令牌'))
    check('missing impact token cannot mutate any task', missing['successful']==0 and all(str(N._read(r['name']).modified)==r['expected_modified'] for r in changes))
    stale = cmd('schedule_adjust',dict(rows=[dict(r,preview_token='0'*64) for r in changes],risk_acknowledged=1,
                acknowledged=1,targets_confirmed=1,reason='【演示】拒绝与实际来源不符的影响摘要'))
    check('incorrect impact token cannot mutate any task',stale['successful']==0 and all(str(N._read(r['name']).modified)==r['expected_modified'] for r in changes))
    changes = [dict(r['row'],preview_token=r['result']['preview_token']) for r in preview['rows']]
    change_body = dict(rows=changes,risk_acknowledged=1,acknowledged=1,targets_confirmed=1,
        reason='【演示】本人核对两项真实影响后批量改约',notice_text='【演示】新预约须重新核对，仅院内通知留痕')
    change_request = str(uuid4())
    rescheduled = cmd('schedule_adjust',change_body,change_request)
    check('batch adjustment saves both actual changes', rescheduled['successful']==2 and rescheduled['failed']==0)
    notice_counts = {r['result']['change']:frappe.db.count(Changes.NOTICE,{'schedule_change':r['result']['change']}) for r in rescheduled['rows']}
    replay = cmd('schedule_adjust',change_body,change_request)
    check('same adjustment request retains original changes and deduplicates notices',replay['name']==rescheduled['name'] and all(
        frappe.db.count(Changes.NOTICE,{'schedule_change':name})==count for name,count in notice_counts.items()))
    for actual, expected in zip(rescheduled['rows'], changes):
        saved = Changes.get_state(actual['result']['change'])
        check('change keeps old/new versions and actual local notification rows '+str(actual['index']),
            saved['before_booking'] and saved['after_booking'] and saved['before_booking']!=saved['after_booking'] and saved['notices']
            and saved['external_notifications_sent'] is False and saved['billing_created'] is False
            and str(N._read(expected['name']).starts_at)==expected['starts_at'])
    made['change_batch'] = rescheduled['name']
    frappe.db.commit()

    # Place one second-episode source on the same date as a first-episode task.
    foreign_row = free(0, orders[1])
    foreign = cmd('schedule_save', dict(rows=[foreign_row],risk_acknowledged=1,reason='【演示】另一疗程来源，须独立显示'))
    assert foreign['successful']==1
    foreign_task = foreign['rows'][0]['task']
    made['other_episode_task'] = foreign_task
    filters = dict(patient=f['patient'],encounter=f['encounter'],encounter_key=f['encounter'],date=str(anchor.date()),scope='visible')
    for ep, own_order, excluded_order in ((episodes[0],orders[0],orders[1]),(episodes[1],orders[1],orders[0])):
        scoped = dict(filters,episode=ep,patient_episode=ep)
        board = A.queue('01',scoped,1)
        check('calendar exact episode sources '+ep, bool(board['rows']) and all(r['rehab_order']==own_order for r in board['rows']) and all(r['rehab_order']==own_order for r in board['board']['tasks']))
        pool = A.queue('01',dict(scoped,view='orders'),1)
        check('pending-order pool filters episode before counting and paging '+ep,
              [r['name'] for r in pool['rows']]==[own_order] and pool['total']==1 and not A.queue('01',dict(scoped,view='orders'),2)['rows'])
        arrival = A.queue('02',scoped,1)
        check('arrival queue cannot mix another episode '+ep, bool(arrival['rows']) and all(r['rehab_order']==own_order for r in arrival['rows']))
    nurse = f['users']['nurse']['user']
    for task in (manual_task,foreign_task):Nursing.assign(task,nurse,requires_execution=0,request_id=uuid4().hex)
    for ep, own_order in zip(episodes,orders):
        rows=A.queue('05',dict(filters,episode=ep,patient_episode=ep),1)
        check('nursing queue keeps actual episode scope '+ep, len(rows['rows'])==1 and rows['rows'][0]['rehab_order']==own_order)
    # One bounded real collision: different planners, same patient/person/room slot.
    race_row = free(5)
    race_file = O/('v9-schedule-race-'+suffix+'.json')
    race_data = dict(prefix=made['prefix'],actors=[doctor,'Administrator'],requests=[str(uuid4()),str(uuid4())],
                     go=time.time()+5,data=dict(rows=[race_row],risk_acknowledged=1,reason='【演示】两名排程者同时竞争同一资源'))
    race_file.write_text(json.dumps(race_data,ensure_ascii=False));race_file.chmod(0o600)
    before = task_names(orders[0])
    frappe.db.commit()
    processes = [subprocess.Popen([sys.executable,__file__,'--race-worker',str(race_file),str(index)],
                 stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for index in (0,1)]
    results = []
    completed = [(process,*process.communicate(timeout=45)) for process in processes]
    for process,stdout,stderr in completed:
        assert process.returncode==0, 'Concurrent QA process failed: '+stderr[-1800:]
        results.append(json.loads(stdout.strip().splitlines()[-1]))
    frappe.db.rollback()  # Begin a fresh database snapshot for both committed receipts.
    check('two actual planners racing one resource produce exactly one native booking',
          sum(r['successful'] for r in results)==1 and all(r['successful']==1 or r['failed']==1 or r.get('contention_rejected') for r in results)
          and len(task_names(orders[0])-before)==1)
    for index,result in enumerate(results):
        if result.get('contention_rejected'):
            switch(race_data['actors'][index])
            retry = cmd('schedule_save',race_data['data'],race_data['requests'][index])
            check('explicit same-request retry after native contention reports actual occupied slot',retry['successful']==0 and retry['failed']==1 and len(task_names(orders[0])-before)==1)
            result['retry_batch'] = retry['name']
    switch(doctor)
    made['concurrent_results'] = results
    check('unsigned planned order is still blocked from actual treatment authorization', denied(lambda:eligibility.assert_authorized_order(orders[0])))
    check('scheduling created no execution or signature facts', not frappe.db.exists('Rehab Treatment Execution',{'treatment_task':['in',list(task_names(orders[0])|task_names(orders[1]))]}) and all(frappe.db.get_value('Rehab Order',o,'status')=='Awaiting Signature' for o in orders))
    check('original browser and nursing fixture tasks were not modified', all(str(frappe.db.get_value(N.TASK,name,'modified'))==version for name,version in baseline.items()))
    frappe.db.commit()
except Exception:
    frappe.db.rollback()
    failures.append('schedule_success')
    traceback.print_exc()
finally:
    os.umask(0o077)
    (O/'v9-schedule-success-fixture.json').write_text(json.dumps(made,ensure_ascii=False,default=str))
    (O/'v9-schedule-success-results.json').write_text(json.dumps(dict(checks=checks,failures=failures),ensure_ascii=False))
    print('RESULT',len(checks),'passed',len(failures),'failed',flush=True)
    frappe.destroy()
if failures:
    raise SystemExit(1)
