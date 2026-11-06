"""Isolated real-Frappe acceptance for quality, corrective actions and rule review.

Creates explicitly marked demonstration sources in the dedicated V10 QA site.
Only job dispatch is suppressed so the same production job functions can be run
deterministically; no clinical permission, scoring, review or source API is mocked.
"""
import json,os,traceback
from datetime import timedelta
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import frappe,rehab
from frappe.utils import now_datetime,nowdate,add_days

O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect()
checks=[];failures=[];created={}

def check(label,value=True):
    assert value,label
    checks.append(label);print('PASS',label,flush=True)

def switch(user):
    frappe.set_user(user);frappe.local.session.data.csrf_token='isolated-v10-quality-only'

def denied(fn):
    marker='v10_denied_'+uuid4().hex[:10];frappe.db.savepoint(marker)
    try:fn()
    except (frappe.ValidationError,frappe.PermissionError):
        frappe.db.rollback(save_point=marker);frappe.clear_messages();return True
    raise AssertionError('Expected rejection')

try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import document_v10_api as API,document_v10_store as S,document_v10_quality as Q,document_v10_metrics as M,document_v10_rectification as R
    from rehab import assessment_api as A
    fixture=O/'v9-treatment-fixture.json'
    if not fixture.exists():fixture=Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json')
    f=json.loads(fixture.read_text());doctor=f['users']['doctor']['user'];reviewer=f['users']['receiver']['user'];outsider=f['users']['outsider']['user']
    suffix=uuid4().hex[:8];switch('Administrator')
    # A professional reviewer also needs explicit original-record audit access.
    # This role is added only to this copied, isolated demonstration account.
    frappe.get_doc('User',reviewer).add_roles('Rehab Auditor');frappe.clear_cache(user=reviewer)
    assert frappe.db.get_value('Patient',f['patient'],'patient_name').startswith('【演示】')
    seed=frappe.get_doc('Rehab Order',f['v9_order']);company=seed.company;department=seed.clinical_department
    label='【演示】V10质控工程验收 '+suffix
    parameter=frappe.get_doc(dict(doctype='Patient Assessment Parameter',assessment_parameter=label+'题项')).insert(ignore_permissions=True)
    template=frappe.get_doc(dict(doctype='Patient Assessment Template',assessment_name=label,assessment_description='【演示】工程接口验收，不构成医疗量表或临床结论。',scale_min=0,scale_max=1,parameters=[dict(assessment_parameter=parameter.name)])).insert(ignore_permissions=True)
    allocated=A.assign_assessments(patient=f['patient'],company=company,care_setting=seed.care_setting,department=department,stage='Initial',due_date=add_days(nowdate(),-1),assignments=[dict(template=template.name,assignee=doctor,role='Rehab Physician')],remarks='【演示】人为构造逾期工程样本',request_id='v10-quality-'+suffix,inpatient_record=seed.inpatient_record,patient_encounter=seed.patient_encounter)
    task=allocated['tasks'][0]['name'];created['task']=task;frappe.db.commit()
    cmd=lambda action,data,request=None:API.command(action,request or str(uuid4()),data)
    fresh=lambda name:dict(name=name,expected_modified=str(S.read(name).modified))
    rule_data=dict(company=company,title=label,rule_code='QC-QA-'+suffix,rule_type='assessment_timeliness',numerator='截止前完成的任务',denominator='统计期间到期的授权任务',exclusions='取消任务与不可取得依据的对象分列',time_basis='due_date',deduplication='每原任务一次',threshold_hours=0,responsible=doctor,department=department,warning=dict(mode='提示',threshold=80,recipient=reviewer,channel='站内通知',dedupe_hours=24))
    rule=cmd('metric_save',rule_data)['name'];created['rule']=rule
    with patch('frappe.enqueue',return_value={'job':'isolated deterministic dispatch'}):trial=cmd('metric_trial',dict(fresh(rule),starts_on=add_days(nowdate(),-1),ends_on=nowdate()))['name']
    frappe.db.commit();M.calculate_job(trial);switch('Administrator');t=S.read(trial)
    check('real source trial completed',t.status=='Succeeded')
    check('trial denominator includes unique actual task',any(r['source_ref']['name']==task for r in S.value(t)['rows']))
    check('rule cannot be approved by its applicant',denied(lambda:cmd('metric_review',dict(fresh(rule),decision='approve',note='【演示】自审应拒绝',effective_at=str(now_datetime()+timedelta(hours=1)),confirmed=True))))
    cmd('metric_submit',dict(fresh(rule),reviewer=reviewer,note='【演示】独立审核申请',confirmed=True));switch(reviewer)
    due=now_datetime()+timedelta(seconds=1)
    approved=cmd('metric_review',dict(fresh(rule),decision='approve',note='【演示】独立核对规则及试算',effective_at=str(due),confirmed=True))
    check('approval schedules but does not activate early',approved['status']=='Scheduled')
    # Advance only the activation clock; database sources and actual clinical clocks remain real.
    with patch('rehab.document_v10_quality.now_datetime',return_value=due+timedelta(seconds=1)):Q.current_rule(S.read(rule,True))
    frappe.db.commit();switch('Administrator');check('approved rule activates with retained review event',S.read(rule).status=='Effective')
    with patch('frappe.enqueue',return_value={'job':'isolated deterministic dispatch'}):batch=cmd('qc_run',dict(company=company,department=department,starts_on=add_days(nowdate(),-1),ends_on=nowdate(),rule_names=[rule],patient=f['patient']))['name']
    frappe.db.commit();Q.run_batch(batch);switch('Administrator');created['batch']=batch
    check('real quality batch succeeds',S.read(batch).status=='Succeeded')
    warning=S.value(S.read(batch))['results'][0]['warning']
    check('approved warning creates an actual internal notification',warning.get('triggered') and warning.get('delivery',{}).get('name'))
    with patch('frappe.enqueue',return_value={'job':'isolated deterministic dispatch'}):repeat_batch=cmd('qc_run',dict(company=company,department=department,starts_on=add_days(nowdate(),-1),ends_on=nowdate(),rule_names=[rule],patient=f['patient']))['name']
    frappe.db.commit();Q.run_batch(repeat_batch);switch('Administrator')
    check('repeat warning scope is deduplicated',S.value(S.read(repeat_batch))['results'][0]['warning']['status']=='Deduplicated')
    hit=next(h for h in Q.detail(batch)['hits'] if h['content']['source_ref']['name']==task)
    created['hit']=hit['name'];snapshot=hit['content']
    check('snapshot keeps the original overdue deadline',snapshot['facts']['due_at'][:10]==add_days(nowdate(),-1))
    r=cmd('qc_generate_issues',dict(fresh(batch),hit_names=[hit['name']],confirmed=True));issue=r['issue_names'][0];created['issue']=issue
    again=cmd('qc_generate_issues',dict(fresh(batch),hit_names=[hit['name']],confirmed=True))
    check('repeat confirmation does not duplicate issue',again['issue_names']==[issue])
    cmd('issue_assign',dict(fresh(issue),responsible=doctor,reviewer=reviewer,due_at=str(now_datetime()+timedelta(days=1)),note='【演示】责任与复核分离'))
    switch(doctor);cmd('issue_accept',dict(fresh(issue),confirmed=True))
    check('missing source evidence blocks submission',denied(lambda:cmd('issue_feedback_submit',dict(fresh(issue),confirmed=True))))
    taskdoc=A._read_task(task);A.submit_assessment(task,responses=[dict(idx=r.idx,answered=1,score=r.minimum_score or 0) for r in taskdoc.responses],conclusion='【演示】行政接口检查完成，不构成诊断',recommendations='【演示】无需医疗动作',expected_modified=str(taskdoc.modified),assessed_at=str(now_datetime()))
    current=Q.source(dict(doctype='Rehab Assessment Task',name=task));evidence=[Q.ref_of(current)]
    cmd('issue_feedback_save',dict(fresh(issue),cause='【演示】工程构造逾期',measures='【演示】源表单通过原评估接口补齐',completed_at=str(now_datetime()),evidence=evidence,attachments=[]))
    cmd('issue_feedback_submit',dict(fresh(issue),confirmed=True))
    check('responsible clinician cannot self-review',denied(lambda:cmd('issue_review',dict(fresh(issue),decision='approve',note='【演示】自审阻断',confirmed=True))))
    switch(reviewer);cmd('issue_review',dict(fresh(issue),decision='return',note='【演示】请补充措施说明',supplement_due_at=str(now_datetime()+timedelta(days=2)),confirmed=True))
    check('return retains submitted evidence round',len(S.value(S.read(issue))['rounds'])==1)
    switch(doctor);cmd('issue_feedback_save',dict(fresh(issue),cause='【演示】补充原因',measures='【演示】核验源版本与实际完成时间',completed_at=str(now_datetime()),evidence=evidence,attachments=[]));cmd('issue_feedback_submit',dict(fresh(issue),confirmed=True))
    switch(reviewer);cmd('issue_review',dict(fresh(issue),decision='approve',note='【演示】独立核对版本证据',confirmed=True));check('review approval is separate from closure',S.read(issue).status=='Approved')
    payload=dict(fresh(issue),note='【演示】完整证据后关闭',confirmed=True);request=str(uuid4());closed=cmd('issue_close',payload,request)
    check('duplicate closure recovers original operation',cmd('issue_close',payload,request)['operation']==closed['operation'])
    check('closure retains original hit evidence',S.value(S.read(hit['name']))==snapshot)
    switch('Administrator');cmd('issue_reopen',dict(fresh(issue),note='【演示】保留历史重新核查'));check('reopen preserves prior review rounds',len(S.value(S.read(issue))['rounds'])==2)
    exclusion=cmd('qc_exclusion_save',dict(hit=hit['name'],reason='【演示】原命中为工程人为样本，申请独立复核',evidence=evidence))['name']
    cmd('qc_exclusion_submit',dict(fresh(exclusion),reviewer=reviewer,confirmed=True));switch(reviewer)
    cmd('qc_exclusion_review',dict(fresh(exclusion),decision='approve',note='【演示】确认工程样本误报',confirmed=True));check('exclusion retains hit but marks review disposition',S.read(hit['name']).status=='Excluded')
    switch('Administrator')
    with patch('frappe.enqueue',return_value={'job':'isolated deterministic dispatch'}):report=cmd('metric_report',dict(fresh(rule),starts_on=add_days(nowdate(),-1),ends_on=nowdate()))['name']
    frappe.db.commit();M.calculate_job(report);switch('Administrator');created['report']=report
    report_value=S.value(S.read(report));check('formal report fixes rule and denominator',report_value['rule_name']==rule and report_value['denominator']>0)
    M.download_report(report);check('report produces real CSV bytes',bytes(frappe.local.response.filecontent).startswith(b'\xef\xbb\xbf'));frappe.local.response.clear()
    package_data=dict(company=company,title=label+'评审包',purpose='【演示】仅工程验收',records=[dict(doctype=S.RECORD,name=report),dict(doctype='Rehab Assessment Task',name=task)],excluded=[])
    preview=M.package_preview(package_data);package=cmd('metric_package_generate',dict(package_data,scope_digest=preview['scope_digest'],confirmed=True))['name'];created['package']=package
    M.download_package(package);payload=bytes(frappe.local.response.filecontent);check('review pack produces real ZIP bytes',payload.startswith(b'PK'));frappe.local.response.clear()
    M.download_package(package);check('same snapshot yields identical file bytes',bytes(frappe.local.response.filecontent)==payload);frappe.local.response.clear()
    switch(outsider);check('unauthorized user cannot download another approved package',denied(lambda:M.download_package(package)))
    switch('Administrator');frappe.db.commit()
except Exception:
    failures.append('workflow');traceback.print_exc();frappe.db.rollback()
finally:
    os.umask(0o077);O.mkdir(exist_ok=True)
    (O/'v10-quality-results.json').write_text(json.dumps(dict(checks=checks,failures=failures,created=created),ensure_ascii=False))
    print('RESULT',len(checks),'passed',len(failures),'failed',flush=True)
    frappe.destroy()
    if failures:raise SystemExit(1)
