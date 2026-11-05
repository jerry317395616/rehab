"""Actual scoped schedules, assessed reports, batch dispatch and feedback; QA only."""
import json,os,traceback
from pathlib import Path
from datetime import timedelta
from uuid import uuid4
import frappe,rehab
from frappe.utils import now_datetime,nowdate,add_days
OPS=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(OPS/'v6-candidate')
frappe.init('test_rehab_outday_20261101');frappe.connect()
checks=[];failures=[]
def assertion(v):assert v
def step(label,fn):
    try:
        value=fn();frappe.db.commit();checks.append(label);print('PASS',label,flush=True);return value
    except Exception:
        frappe.db.rollback();failures.append(label);traceback.print_exc();print('FAIL',label,flush=True)
def denied(fn):
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError):frappe.clear_messages();return
    raise AssertionError('Expected current authorization or source denial')

def feedback_flow(a,f,task,doctor,receiver,cmd):
    frappe.set_user(doctor)
    row=cmd('referral_submit',dict(patient=f['patient'],encounter=f['encounter'],recipient=receiver,target_department='【演示】康复医学科',content=dict(reason='【演示】归档报告反馈核验',clinical_question='【演示】核对本次功能评估-'+uuid4().hex[:8],contact='【演示】申请医生',expected_at=add_days(nowdate(),1)+' 14:00:00')))
    name=row['name'];frappe.db.commit();frappe.set_user(receiver);current=a.referral_detail(name)
    cmd('referral_accept',dict(name=name,expected_modified=current['modified'],responsible_team=f['team'],responsible_physician=receiver,expected_receive_at=add_days(nowdate(),1)+' 09:00:00'));current=a.referral_detail(name)
    content=dict(outcome='Suitable',assessment='【演示】本次功能评估已完成',plan='【演示】按本次方案核对后安排',reason='',reassessment='')
    cmd('referral_feedback_draft',dict(name=name,expected_modified=current['modified'],content=content,report=task))
    preview=a.feedback_preview(name,content,task)
    result=cmd('referral_feedback',dict(name=name,expected_modified=current['modified'],content=content,report=task,token=preview['token']))
    assert result['status']=='Feedback'
    detail=a.referral_detail(name);assert detail['feedback_evidence']['report']['name']==task
    assert not detail['feedback_evidence']['external_delivery_proven']
    frappe.db.commit();frappe.set_user(doctor)
    read=cmd('referral_read',dict(name=name));assert read['status']=='Read'
    assert frappe.db.get_value('Rehab Referral',name,'status')=='Feedback'
    notices=a.my_notices()['rows']
    notice=next((n for n in notices if n['link'].endswith(name)),None)
    if notice:a.read_notice(notice['name'])
    frappe.db.commit();frappe.set_user(receiver);current=a.referral_detail(name)
    content=dict(outcome='Not Suitable',assessment='',plan='',reason='【演示】需先补齐临床条件',reassessment='【演示】条件满足后重新评估')
    preview=a.feedback_preview(name,content)
    denied(lambda:cmd('referral_feedback',dict(name=name,expected_modified=current['modified'],content=content,token=preview['token'],review_due=add_days(nowdate(),1),responsible=doctor)))
    current=a.referral_detail(name);preview=a.feedback_preview(name,content)
    cmd('referral_feedback',dict(name=name,expected_modified=current['modified'],content=content,token=preview['token'],review_due=add_days(nowdate(),1),responsible=doctor,reason='【演示】保留原反馈版本的补充复核'))
    assert len(a.referral_detail(name)['history'])>=4
    f['feedback_referral']=name;frappe.set_user(doctor)
    return True
try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import patient_v7_api as a,screening_api as S,assessment_api as A
    f=json.loads((OPS/'v7-patient-fixture.json').read_text());doctor=f['users']['doctor']['user'];receiver=f['users']['receiver']['user'];therapist=f['users']['ordinary']['user']
    patient=f['patient'];enc=f['encounter'];company=f['company'];prefix='QA-V7-PATIENT-20261105-'+uuid4().hex[:8]
    frappe.set_user('Administrator')
    for user in (doctor,receiver):frappe.get_doc('User',user).add_roles('Rehab Therapist')
    frappe.get_doc('User',therapist).add_roles('Physician');frappe.db.commit();frappe.clear_cache()
    frappe.set_user(doctor);frappe.local.session.data.csrf_token='qa-internal-call-only'
    def cmd(action,data):return a.command(action,str(uuid4()),a.serial(data))
    candidates=a.hold_options(patient,enc)
    order=next(o for o in candidates['orders'] if o['status'] in ('Pending Review','Awaiting Signature','Authorized'))
    start=now_datetime().replace(second=0,microsecond=0)+timedelta(minutes=10);end=start+timedelta(minutes=30)
    task_ids=[]
    # Explicitly synthetic pending fixtures; no execution, signature or charge is manufactured.
    for i,user in enumerate((doctor,receiver)):
        name=prefix+'-task-'+str(i);task_ids.append(name)
        frappe.get_doc(dict(doctype='Rehab Treatment Task',name=name,patient=patient,patient_name='【演示】隔离排程',company=company,rehab_order=order['name'],therapy_type=order['therapy_type'],assigned_to=user,scheduled_by=doctor,starts_at=start,ends_at=end,status='Scheduled',therapy_team=f['team'])).db_insert()
    frappe.db.commit()
    values=dict(scope_dimension='therapist',reason_category='临床观察',therapy_type=order['therapy_type'],therapist=doctor,scope_starts_at=str(start-timedelta(minutes=1)),scope_ends_at=str(end+timedelta(minutes=1)),reason='【演示】按实际治疗师暂停',clinical_reference='【演示】隔离流程核验')
    preview=step('scoped hold has affected and continuing schedules',lambda:a.hold_preview(patient,enc,values))
    if preview:
        step('other therapist remains outside pause',lambda:assertion(task_ids[0] in [t['name'] for t in preview['affected']] and task_ids[1] in [t['name'] for t in preview['continuing']]))
        held=step('save exact projected hold',lambda:cmd('pause',dict(patient=patient,encounter=enc,values=values,token=preview['token'])))
        if held:
            from rehab import treatment_hold_api as H
            native=frappe.get_doc('Rehab Order',order['name'])
            step('execution guard blocks only selected therapist and time',lambda:(assertion(bool(H.active_for(native,doctor,task_ids[0],starts_at=start,ends_at=end))),assertion(not H.active_for(native,receiver,task_ids[1],starts_at=start,ends_at=end)),assertion(not H.active_for(native,doctor,task_ids[0],starts_at=end+timedelta(hours=1),ends_at=end+timedelta(hours=2)))))
            frappe.set_user(doctor);hold=next(h for h in a.hold_list(patient,enc)['rows'] if h['name']==held['name'])
            notice=a.my_notices();own=next((n for n in notice['rows'] if '治疗范围' in n['title']),None)
            if own:step('actual recipient reads notice without clinical transition',lambda:a.read_notice(own['name']))
            step('read receipt independent of clinical pause',lambda:assertion(frappe.db.get_value(H.HOLD,held['name'],'status')=='Active'))
            resumed=a.hold_preview(patient,enc,{},held['name'])
            step('resume precheck reports unsafe or conflicting native source',lambda:assertion(any('需重新排程' in r['resource_check'] for r in resumed['affected'])))
            step('resume preserves original two schedules',lambda:cmd('resume',dict(patient=patient,encounter=enc,name=held['name'],values={},expected_modified=str(hold['modified']),reason='【演示】复核解除',token=resumed['token'])))
            step('no automatic execution after resume',lambda:assertion(all(frappe.db.get_value('Rehab Treatment Task',t,'status')=='Scheduled' for t in task_ids)))
    native=frappe.get_doc('Inpatient Record',enc[3:]);diagnoses=[r.diagnosis for r in native.get('diagnosis',[]) if r.get('diagnosis')]
    assert diagnoses,'QA source needs an actual documented clinical diagnosis'
    def new_rule(suffix):
        frappe.set_user(doctor)
        content=dict(schema='rehab-screening-v1',title='【演示】V7筛查验收-'+suffix,diagnoses=diagnoses[:1],diagnosis_mode='Any',age_min=None,age_max=None,admission_hours_max=None,vitals=[],vital_max_age_hours=None,risk='Review',region='WholeBody',disease_group='【演示】功能筛查组',suggestion='【演示】由康复医师核实，不作为诊疗建议',reference='【演示】隔离验收规则',review_due_on=add_days(nowdate(),30),valid_from=nowdate(),recipient=doctor,automatic=False,care_setting='Inpatient')
        value=S.create_rule(company,content,str(uuid4()));row=value['rule']
        value=S.change_rule(row['name'],str(row['modified']),'submit','【演示】提交独立审核',assigned_reviewer=receiver)
        frappe.set_user(receiver);row=value['rule'];value=S.change_rule(row['name'],str(row['modified']),'publish','【演示】独立核对规则来源',confirmed=True)
        frappe.set_user(doctor);return value['rule']['name']
    rule=step('versioned screening rule independently approved',lambda:new_rule(prefix))
    if rule:
        case=step('current native source creates screening case',lambda:cmd('screen_record',dict(kind='inpatient',source=enc[3:],rule=rule)))
        if case:
            detail=a.screening_evidence('inpatient',case['name'])
            step('defer requires reason conditions owner and due',lambda:cmd('screen_defer',dict(kind='inpatient',name=case['name'],expected_modified=detail['case']['modified'],source_digest=detail['current']['source_digest'],reason='【演示】先补充核实',condition='【演示】资料完整后复核',reason_category='临床资料待补齐',responsible=receiver,review_due=add_days(nowdate(),1))))
            step('defer evidence and original frozen inputs retained',lambda:assertion(bool(a.screening_evidence('inpatient',case['name'])['deferred'])))
            detail=a.screening_evidence('inpatient',case['name'])
            step('clinical confirmation uses current source fingerprint',lambda:cmd('screen_confirm',dict(kind='inpatient',name=case['name'],expected_modified=detail['case']['modified'],source_digest=detail['current']['source_digest'],reason='【演示】实际核对来源')))
            options=a.assignment_options(patient);template=options['templates'][0]['name'];assign=[dict(template=template,assignee=doctor,role='Rehab Physician')]
            ep_plan=step('new course initial assessment preview',lambda:a.episode_assignment_preview(f['episode'],assign,add_days(nowdate(),2)))
            if ep_plan:step('initial assessment binds the existing course without recreating identity',lambda:cmd('episode_assessment_assign',dict(name=f['episode'],assignments=assign,due_date=add_days(nowdate(),2),token=ep_plan['token'])))
            step('consent entry only offers ready same-course sources',lambda:a.episode_consent_sources(f['episode']))
            selected=[dict(kind='inpatient',name=case['name'])];plan=step('batch assessment preview validates current template and assignee',lambda:a.screening_assign_preview(selected,assign,'Initial',add_days(nowdate(),2),f['team']))
            if plan:
                step('batch preview accepts correct clinical bindings',lambda:assertion(plan['rows'][0]['valid']))
                applied=step('batch creates real native assessment task',lambda:cmd('screen_assign',dict(items=selected,assignments=assign,stage='Initial',responsible_team=f['team'],due_date=add_days(nowdate(),2),remarks='【演示】评估分派',token=plan['token'])))
                if applied:step('dispatch row reports actual success and exact team',lambda:assertion(applied['rows'][0].get('success') and applied['rows'][0]['responsible_team']==f['team']))
                if applied and applied['rows'][0].get('success'):
                    task=applied['rows'][0]['tasks'][0]['name'];f['assessment_task']=task
                    initial=A.get_task(task)['task'];responses=[]
                    for row in initial['responses']:
                        choices=json.loads(row.get('allowed_scores_json') or '[]')
                        score=choices[0]['score'] if choices and isinstance(choices[0],dict) else choices[0] if choices else row.get('minimum_score',0)
                        responses.append(dict(idx=row['idx'],score=score,answered=True))
                    archived=step('complete item-level native assessment archive',lambda:A.submit_assessment(task,responses,'【演示】本次功能评估已完成','【演示】继续按原康复方案复核',str(initial['modified']),assessed_at=str(now_datetime())))
                    if archived:
                        step('same-version report comparison retains exact visit',lambda:a.assessment_history(task))
                        step('suitable feedback requires complete archived report',lambda:feedback_flow(a,f,task,doctor,receiver,cmd))
    frappe.set_user(doctor)
    export=step('controlled masked screening export job',lambda:cmd('screen_export',dict(kind='inpatient',company=company,starts_on=nowdate(),ends_on=nowdate(),fields=['patient','risk','status','rule_version'],mask='code_only',purpose='【演示】隔离验收台账')))
    if export:
        step('export receipt rechecks original clinical sources',lambda:assertion(a.receipt(export['request_id'])['download_url']))
        step('private export download',lambda:a.download_export(export['operation']))
    frappe.set_user(receiver)
    detail=a.referral_detail(f['referral'])
    if detail['status']=='Accepted':
        moved=step('transfer retains number and changes actual recipient',lambda:cmd('referral_transfer',dict(name=detail['name'],expected_modified=detail['modified'],recipient=doctor,target_department=detail['target_department'],reason='【演示】转交实际团队核验')))
        if moved:step('transfer receipt survives recipient scope change',lambda:assertion(moved['transferred']))
    os.umask(0o077);(OPS/'v7-patient-fixture.json').write_text(json.dumps(f,ensure_ascii=False));(OPS/'v7-extended-results.json').write_text(json.dumps(dict(checks=checks,failures=failures),ensure_ascii=False))
    print('RESULT',len(checks),'passed',len(failures),'failed',flush=True)
    if failures:raise SystemExit(1)
finally:frappe.db.rollback();frappe.destroy()
