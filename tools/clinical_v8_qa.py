"""Real Frappe clinical flow acceptance; synthetic sources, isolated QA DB only."""
import json,os,traceback
from pathlib import Path
from uuid import uuid4
import frappe,rehab
from frappe.utils import nowdate,add_days,now_datetime

O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(O/'v6-candidate')
frappe.init('test_rehab_outday_20261101');frappe.connect()
checks=[];failures=[]


def ok(value):assert value
def step(label,fn):
    try:
        result=fn();frappe.db.commit();checks.append(label);print('PASS',label,flush=True);return result
    except Exception:
        frappe.db.rollback();failures.append(label);traceback.print_exc();print('FAIL',label,flush=True)


def denied(fn):
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError):frappe.clear_messages();return True
    raise AssertionError('Expected controlled rejection')


try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import clinical_v8_api as a,clinical_v8_store as s,assessment_api as A
    f=json.loads((O/'v7-patient-fixture.json').read_text());doctor=f['users']['doctor']['user'];reviewer=f['users'].get('receiver',f['users']['reviewer'])['user']
    assert doctor!=reviewer
    frappe.set_user('Administrator')
    assert frappe.db.get_value('Patient',f['patient'],'patient_name').startswith('【演示】')
    title='【演示】V8行政核验-'+uuid4().hex[:8];parameters=[]
    for i in range(2):
        name=title+'项目'+str(i+1)
        frappe.get_doc(dict(doctype='Patient Assessment Parameter',assessment_parameter=name)).insert(ignore_permissions=True)
        parameters.append(dict(assessment_parameter=name))
    scale=frappe.get_doc(dict(doctype='Patient Assessment Template',assessment_name=title,assessment_description='【演示】仅隔离环境行政接口核验，不作为临床量表或诊疗依据。',scale_min=0,scale_max=1,parameters=parameters)).insert(ignore_permissions=True)
    frappe.db.commit();frappe.set_user(doctor);frappe.local.session.data.csrf_token='qa-internal-only'
    cmd=lambda action,data,request=None:a.command(action,request or str(uuid4()),frappe.as_json(data))
    context=dict(patient=f['patient'],encounter=f['encounter'],episode=f['episode'])
    visit=s.context(**context);company=visit.company;tomorrow=add_days(nowdate(),1)
    assignment=dict(patients=[context],assignments=[dict(template=scale.name,assignee=doctor,role='Rehab Physician')],stage='Initial',due_date=tomorrow)
    planned=step('assessment assignment preview',lambda:a.preview('01','assignment',assignment))
    allocated=step('assessment assignment creates actual native task',lambda:cmd('assessment_assign',dict(assignment,token=planned['token']))) if planned else None
    if allocated:
        task=allocated['results'][0]['tasks'][0]['name'];f['v8_task']=task
        opened=step('start native task in private workspace',lambda:cmd('assessment_start',dict(name=task,episode=f['episode'])))
        if opened:
            w=a.detail('01',task);record=w['workspace_record'];f['v8_assessment_record']=record['name']
            step('record root equals real original identifier',lambda:ok(record['root_record']==record['name']))
            content={k:w['content'][k] for k in ('answers','conclusion','recommendations','problem','goal','review_on','observed_at','notes')}
            content['answers'][0]=dict(idx=1,state='Answered',score=0,reason='')
            content['answers'][1]=dict(idx=2,state='Unable',score=None,reason='')
            key=str(uuid4());payload=dict(name=task,expected_modified=record['modified'],native_modified=w['task']['modified'],content=content)
            saved=step('zero and unable draft persist separately',lambda:cmd('assessment_save',payload,key))
            if saved:
                step('same request returns original draft receipt',lambda:ok(cmd('assessment_save',payload,key)['operation']==saved['operation']))
                step('same request cannot change payload',lambda:denied(lambda:cmd('assessment_save',dict(payload,content=dict(content,notes='different')),key)))
                latest=a.detail('01',task);step('unable and zero are not a completed total',lambda:ok(latest['score']['total'] is None and latest['content']['answers'][0]['score']==0 and latest['content']['answers'][1]['state']=='Unable'))
                content.update(observed_at=str(now_datetime().replace(microsecond=0)),review_on=tomorrow,problem='【演示】行政核验问题',conclusion='【演示】仅工程测试结论',recommendations='【演示】不形成临床建议')
                content['answers'][1]=dict(idx=2,state='Answered',score=1,reason='')
                cmd('assessment_save',dict(name=task,expected_modified=latest['workspace_record']['modified'],native_modified=latest['task']['modified'],content=content));latest=a.detail('01',task)
                before=step('assessment completeness preview is true',lambda:a.preview('01','entry',dict(name=task,content=content)))
                submitted=step('complete data freezes but waits for signatures',lambda:cmd('assessment_submit',dict(name=task,expected_modified=latest['workspace_record']['modified'],native_modified=latest['task']['modified'],content=content,token=before['token']))) if before else None
                if submitted:
                    latest=a.detail('01',task)
                    step('unsigned completed data does not claim formal signed report',lambda:ok(latest['workspace_record']['status']=='Pending Signature' and not latest['signature']['verified']))
                    step('frozen report cannot be overwritten by draft save',lambda:denied(lambda:cmd('assessment_save',dict(name=task,expected_modified=latest['workspace_record']['modified'],native_modified=latest['task']['modified'],content=content))))
                    step('personal signature reports actual unconfigured provider',lambda:ok(cmd('signature_request',dict(name=latest['workspace_record']['name'],expected_modified=latest['workspace_record']['modified']))['blocked']))
                    step('report original data remains readable',lambda:a.detail('02',task))
    project=frappe.get_list('Therapy Type',filters={'disabled':0},pluck='name',limit_page_length=1)[0]
    team=f['team'];goal=None;plan=None
    if f.get('v8_task'):
        goal=step('create patient goal with actual native baseline',lambda:cmd('goal_save',dict(context,content=dict(title='【演示】V8目标',goal_type='Long Term',parent='',description='【演示】工程核验目标',baseline=f['v8_task'],method='【演示】比较原始记录，仅工程验证',due_on=tomorrow,responsible=doctor,baseline_observation='【演示】原分值引用',target='【演示】行政核验状态'))))
    items=[dict(therapy_type=project,frequency='【演示】每周一次，仅工程核验',sessions=1,starts_on=nowdate(),ends_on=tomorrow,responsible_role='Rehab Therapist',team=team,resource='【演示】不占用实际资源',purpose='【演示】仅隔离方案接口核验')]
    value=dict(title='【演示】V8治疗方案',starts_on=nowdate(),ends_on=tomorrow,review_on=tomorrow,physician=doctor,goals=[goal['name']] if goal else [],items=items)
    plan=step('create plan draft without creating orders or charges',lambda:cmd('plan_save',dict(context,content=value)))
    if plan:
        current=a.detail('03',plan['name']);requested=step('submit plan for independent clinical review',lambda:cmd('plan_submit',dict(name=current['name'],expected_modified=current['modified'],reviewer=reviewer)))
        if requested:
            current=a.detail('03',plan['name']);step('author cannot approve another assigned reviewer',lambda:denied(lambda:cmd('plan_review',dict(name=current['name'],expected_modified=current['modified'],decision='approve',note='【演示】不应成功'))))
            frappe.set_user(reviewer);step('actual independent clinician approves plan',lambda:cmd('plan_review',dict(name=current['name'],expected_modified=current['modified'],decision='approve',note='【演示】独立核对仅工程数据')));frappe.set_user(doctor)
    prescription=dict(schema='rehab-prescription-v1',duration_min=10,duration_max=20,period_kind='Calendar',period_days=7,period_limit=1,gap_minutes=0,weekdays=[0,1,2,3,4,5,6],equipment='Optional',risk=dict(disposition='Clear',assessed_at=str(now_datetime().replace(microsecond=0)),checks=[dict(key='demo_check',label='【演示】工程核验条目',result='Clear',finding='')],precautions=''))
    order_item=dict(kind='Treatment',care_setting='Inpatient' if f['encounter'].startswith('ip:') else 'Outpatient',therapy_type=project,sessions=1,start_date=nowdate(),end_date=tomorrow,order_term='Temporary',team=team,execution_role='Rehab Therapist',clinical_reviewer=reviewer,notes='【演示】禁止实际治疗，工程流程核验',prescription=prescription,overlap_reason='【演示】隔离流程独立核验')
    order=step('save treatment order draft',lambda:cmd('order_save',dict(context,content=dict(title='【演示】V8医嘱申请',items=[order_item]))))
    if order:
        current=a.detail('04',order['name'])['draft'];preview=step('duplicate order preview reads actual current sources',lambda:a.preview('04','duplicates',dict(name=current['name'],expected_modified=current['modified'])))
        if preview:
            sent=step('submit creates actual pending native medical order',lambda:cmd('order_submit',dict(name=current['name'],expected_modified=current['modified'],token=preview['token'])))
            if sent:
                native=sent['results'][0]['name'];f['v8_order']=native
                detail=step('read native order with real schema fields',lambda:a.detail('04',native))
                if detail:
                    frappe.set_user(reviewer);confirmed=step('actual assigned clinical supervisor confirms native order',lambda:cmd('order_review',dict(name=native,expected_modified=detail['modified'],decision='accept',note='【演示】工程核验，不得执行')))
                    if confirmed:
                        detail=a.detail('04',native);step('CA unavailable leaves real order awaiting signature',lambda:ok(detail['status']=='Awaiting Signature' and not detail['execution_gate']['execution_allowed']))
                    frappe.set_user(doctor)
    os.umask(0o077);(O/'v8-clinical-fixture.json').write_text(json.dumps(f,ensure_ascii=False));(O/'v8-clinical-fixture.json').chmod(0o600)
    (O/'v8-clinical-results.json').write_text(json.dumps(dict(checks=checks,failures=failures),ensure_ascii=False))
    print('RESULT',len(checks),'passed',len(failures),'failed',flush=True)
    if failures:raise SystemExit(1)
finally:frappe.db.rollback();frappe.destroy()
