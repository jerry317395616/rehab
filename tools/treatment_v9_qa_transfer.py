"""Bounded native-transfer wrapper integration; isolated synthetic QA sources."""
import json, os, secrets, traceback
from datetime import timedelta
from pathlib import Path
from uuid import uuid4
import frappe, rehab
from frappe.utils import get_datetime
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(O/'v6-candidate')
frappe.init('test_rehab_outday_20261101');frappe.connect()
checks=[];failures=[];made={}

def switch(user):
    frappe.set_user(user);frappe.local.session.data.csrf_token='isolated-v9-qa-only'
def check(label,value):
    assert value,label
    checks.append(label);print('PASS',label,flush=True)
def denied(fn):
    point='transfer_deny_'+uuid4().hex[:10];frappe.db.savepoint(point)
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError):
        try:frappe.db.rollback(save_point=point)
        except Exception:frappe.db.rollback()
        frappe.clear_messages();return True
    raise AssertionError('Expected a controlled rejection')

try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import treatment_v9_api as A,admin_api as Admin,scheduling_api as N,transfer_api as T
    from frappe.utils.password import update_password
    f=json.loads((O/'v9-treatment-fixture.json').read_text())
    source=json.loads((O/'v9-schedule-success-fixture.json').read_text())
    assert source['prefix'].startswith('QA-V9-SCHEDULE-SUCCESS-')
    doctor=f['users']['doctor']['user'];reviewer=f['users']['receiver']['user'];original=source['therapist']
    order=frappe.get_doc('Rehab Order',source['orders'][0]);episode=source['episodes'][0]
    assert order.clinical_notes.startswith('【演示】') and order.status=='Awaiting Signature'
    suffix=uuid4().hex[:8];receiver='qa_v9_transfer_'+suffix+'@example.invalid';password=secrets.token_urlsafe(30)
    switch('Administrator')
    frappe.get_doc(dict(doctype='User',email=receiver,first_name='【演示】V9接收治疗师 '+suffix,
        enabled=1,user_type='System User',send_welcome_email=0,roles=[dict(role='Rehab Therapist')])).insert(ignore_permissions=True)
    update_password(receiver,password,logout_all_sessions=True)
    anchor=get_datetime(order.start_date).replace(hour=8)
    day=anchor+timedelta(days=5)
    shift=frappe.get_doc(dict(doctype='Rehab Staff Shift',therapist=receiver,company=order.company,
        department=order.clinical_department,therapy_type=order.therapy_type,starts_at=day,ends_at=day.replace(hour=18),
        enabled=1,credential_reference='【演示】V9接收能力工程验证，仅覆盖本日')).insert(ignore_permissions=True)
    frappe.db.commit();frappe.clear_cache()
    switch(doctor)
    qualification=dict(title='【演示】V9转派工程资质 '+suffix,company=order.company,department=order.clinical_department,
        staff=receiver,therapy_type=order.therapy_type,valid_from=str(anchor),valid_to=str(anchor+timedelta(days=7)),
        reviewer=reviewer,evidence_reference='【演示】隔离工程验收，非真实执业证明')
    q=Admin.command('01','qualification','save',str(uuid4()),data=qualification)
    q=Admin.command('01','qualification','submit',str(uuid4()),name=q['name'],expected_version=q['version'])
    switch(reviewer)
    q=Admin.command('01','qualification','approve',str(uuid4()),name=q['name'],expected_version=q['version'],extra=dict(reason='【演示】独立临床岗位核验工程资料'))
    switch('Administrator')
    q=Admin.command('01','qualification','activate',str(uuid4()),name=q['name'],expected_version=q['version'])
    switch(doctor);frappe.db.commit()
    made=dict(prefix='QA-V9-TRANSFER-'+suffix,patient=order.patient,encounter=f['encounter'],episode=episode,
        order=order.name,original=original,receiver=dict(user=receiver,password=password,label='【演示】V9接收治疗师 '+suffix),
        shift=shift.name,qualification=q['name'])
    cmd=lambda action,data,request=None:A.command(action,request or str(uuid4()),data)

    def schedule(date):
        for minute in range(9*60,17*60,30):
            start=date.replace(hour=minute//60,minute=minute%60)
            row=dict(rehab_order=order.name,assigned_to=original,room=source['room'],starts_at=str(start),ends_at=str(start+timedelta(minutes=20)))
            if A.preview('01','schedule_slot',dict(row=row))['ready']:
                result=cmd('schedule_save',dict(rows=[row],risk_acknowledged=1,reason='【演示】仅为转派wrapper独立验收新建'))
                assert result['successful']==1
                return result['rows'][0]['task']
        raise AssertionError('No actually free synthetic transfer slot')
    tasks=[schedule(day),schedule(day),schedule(day+timedelta(days=1))]
    made['tasks']=tasks;frappe.db.commit()
    check('three independent native tasks planned without CA authorization',all(N._read(t).assigned_to==original for t in tasks))

    def prepare(task,mode='single',end=None):
        current=N._read(task)
        return dict(name=task,expected_modified=str(current.modified),assigned_to=receiver,episode=episode,mode=mode,
            range_scope='order' if mode=='single' else 'episode-project',effective_from=str(current.starts_at),effective_to=end,
            therapy_team=None,expected_assignment_token=None)
    def request(data,token):
        return dict(data,preview_token=token,reason='【演示】独立转派工程核验',handoff='【演示】完整说明患者、原医嘱、未来安排与未执行边界')
    def state(name,task):
        result=A.detail('04',task)
        return next(r for r in result['transfers'] if r['request']['name']==name)

    single=prepare(tasks[0])
    preview=A.preview('04','transfer',single)
    check('single preview wrapper invokes native scope and returns original task',preview['tasks'][0]['name']==tasks[0] and bool(preview['preview_token']))
    data=request(single,preview['preview_token']);key=str(uuid4())
    sent=cmd('handover_request',data,key)
    check('request wrapper exposes original native request as stable name',sent['name']==sent['request'] and sent['source_task']==tasks[0] and sent['status']=='Pending' and not sent['responsibility_changed'])
    check('request does not transfer current ownership',N._read(tasks[0]).assigned_to==original)
    check('request idempotency preserves original native request',cmd('handover_request',data,key)['name']==sent['name'])
    pending=state(sent['name'],tasks[0]);digest=pending['request']['source_digest']
    check('wrong actor cannot accept for recipient',denied(lambda:cmd('handover_accept',dict(name=sent['name'],expected_digest=digest,acknowledged=1))))
    switch(f['users']['outsider']['user'])
    check('unrelated nurse cannot read the transfer source',denied(lambda:A.detail('04',tasks[0])))
    switch(receiver)
    pending=state(sent['name'],tasks[0])
    check('named recipient receives exact scoped task without general ownership',pending['can_receive'] and not N.task_permission(frappe.get_doc(N.TASK,tasks[0]),'read'))
    acceptance=A.preview('04','accept',dict(name=sent['name'],expected_digest=digest,confirmed=1))
    check('recipient acceptance preview wrapper returns real native insurance state',isinstance(acceptance,dict))
    key=str(uuid4());data=dict(name=sent['name'],expected_digest=digest,acknowledged=1)
    accepted=cmd('handover_accept',data,key)
    check('actual recipient acceptance changes exactly the original native responsibility',accepted['status']=='Accepted' and accepted['responsibility_changed'] and N._read(tasks[0]).assigned_to==receiver)
    check('acceptance request replay retains the exact native decision',cmd('handover_accept',data,key)['decision']==accepted['decision'])
    made['accepted_request']=sent['name'];frappe.db.commit()

    switch(doctor)
    single=prepare(tasks[1]);preview=A.preview('04','transfer',single)
    rejected_request=cmd('handover_request',request(single,preview['preview_token']))
    digest=state(rejected_request['name'],tasks[1])['request']['source_digest']
    switch(receiver)
    key=str(uuid4());data=dict(name=rejected_request['name'],expected_digest=digest,reason_category='时间冲突',reason='【演示】本人拒绝本次交接，仍由原责任人安排')
    rejected=cmd('handover_reject',data,key)
    check('rejection stores an actual recipient decision without silently moving responsibility',rejected['status']=='Rejected' and not rejected['responsibility_changed'] and frappe.db.get_value(N.TASK,tasks[1],'assigned_to')==original)
    check('rejected request replay preserves exact decision',cmd('handover_reject',data,key)['decision']==rejected['decision'])
    made['rejected_request']=rejected_request['name'];frappe.db.commit()

    switch(doctor)
    scope=prepare(tasks[1],'remaining')
    full=A.preview('04','transfer',scope)
    check('future range diagnoses usable and missing-shift occurrences independently',full['diagnostics']['total']==2 and full['diagnostics']['ready_count']==1 and full['diagnostics']['blocked_count']==1 and not full['can_request'])
    check('partly infeasible future range cannot silently create a partial request',denied(lambda:cmd('handover_request',request(scope,full.get('preview_token')))))
    check('blocked range preserves both original responsibilities',all(N._read(t).assigned_to==original for t in tasks[1:]))
    # Native requests are all-or-nothing. An explicitly shortened range is a new
    # full request; the unavailable later occurrence is never silently omitted.
    narrowed=prepare(tasks[1],'remaining',str(N._read(tasks[1]).ends_at))
    viable=A.preview('04','transfer',narrowed)
    check('explicitly narrowed future range contains only the chosen feasible occurrence',viable['can_request'] and [r['name'] for r in viable['tasks']]==[tasks[1]])
    future=cmd('handover_request',request(narrowed,viable['preview_token']))
    digest=state(future['name'],tasks[1])['request']['source_digest']
    switch(receiver)
    A.preview('04','accept',dict(name=future['name'],expected_digest=digest,confirmed=1))
    done=cmd('handover_accept',dict(name=future['name'],expected_digest=digest,acknowledged=1))
    check('recipient accepts only the explicit future range, later task keeps original responsibility',done['status']=='Accepted' and frappe.db.get_value(N.TASK,tasks[1],'assigned_to')==receiver and frappe.db.get_value(N.TASK,tasks[2],'assigned_to')==original)
    made['future_request']=future['name'];frappe.db.commit()
    switch(doctor)
    check('handover queue/detail read actual native decisions',all(any(r.get('transfer_request')==made[key] for r in A.queue('04',dict(patient=order.patient,view='history'),1)['rows']) for key in ('accepted_request','rejected_request','future_request')))
    check('transfers do not create clinical execution or signature authorization',not frappe.db.exists('Rehab Treatment Execution',{'treatment_task':['in',tasks]}) and frappe.db.get_value('Rehab Order',order.name,'status')=='Awaiting Signature')
    frappe.db.commit()
except Exception:
    frappe.db.rollback();failures.append('transfer_wrapper');traceback.print_exc()
finally:
    os.umask(0o077)
    (O/'v9-transfer-fixture.json').write_text(json.dumps(made,ensure_ascii=False,default=str))
    (O/'v9-transfer-results.json').write_text(json.dumps(dict(checks=checks,failures=failures),ensure_ascii=False))
    print('RESULT',len(checks),'passed',len(failures),'failed',flush=True)
    frappe.destroy()
if failures:raise SystemExit(1)
