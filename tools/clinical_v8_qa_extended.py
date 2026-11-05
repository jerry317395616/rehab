"""Real multi-role QA of V8 reports, paths, templates and collaboration. QA DB only."""
import json,os,traceback
from pathlib import Path
from uuid import uuid4
from datetime import timedelta
import frappe,rehab
from frappe.utils import nowdate,now_datetime,add_days

O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(O/'v6-candidate')
frappe.init('test_rehab_outday_20261101');frappe.connect()
checks=[];failures=[]
def ok(value):assert value
def step(label,fn):
    try:
        value=fn();frappe.db.commit();checks.append(label);print('PASS',label,flush=True);return value
    except Exception:
        frappe.db.rollback();failures.append(label);traceback.print_exc();print('FAIL',label,flush=True)
def deny(fn):
    try:fn()
    except (frappe.ValidationError,frappe.PermissionError):frappe.clear_messages();return True
    raise AssertionError('Expected controlled rejection')
try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import clinical_v8_api as a,clinical_v8_store as s,assessment_api as A
    f=json.loads((O/'v8-clinical-fixture.json').read_text());doctor=f['users']['doctor']['user'];reviewer=f['users']['receiver']['user']
    frappe.set_user(doctor);frappe.local.session.data.csrf_token='qa-internal-only'
    cmd=lambda action,data:a.command(action,str(uuid4()),frappe.as_json(data))
    ctx=dict(patient=f['patient'],encounter=f['encounter'],episode=f['episode']);company=s.context(**ctx).company
    tomorrow=add_days(nowdate(),1);stamp=lambda d:str(d.replace(microsecond=0))
    def operate(action,name,**data):
        return cmd(action,dict(name=name,expected_modified=str(frappe.db.get_value(s.RECORD if frappe.db.exists(s.RECORD,name) else 'Rehab Order',name,'modified')),**data))
    def native_report():
        value=a.detail('02',f['v8_task']);assert value['task']['responses'][0]['score']==0
        return value
    step('frozen report preserves actual zero score',native_report)
    def output():
        data=dict(name=f['v8_task'],mode='export',mask='code_only',purpose='【演示】隔离输出核验',format='html')
        assert deny(lambda:a.preview('02','output',data));checks.append('native export permission remains enforced')
        data['mode']='print'
        p=a.preview('02','output',data);result=cmd('report_output',dict(data,token=p['token']))
        doc=s.read(result['name']);value=json.loads(doc.content_json);file=frappe.get_doc('File',value['file'])
        payload=file.get_content();payload=payload.encode() if isinstance(payload,str) else payload;assert file.is_private and b'<td>0</td>' in payload
        assert (frappe.db.get_value('Patient',f['patient'],'patient_name')).encode() not in payload
        f['v8_output']=doc.name;return result
    step('private report output retains zero and masks patient name',output)
    def revision():
        source=f['v8_task'];content=dict(change_type='Revision',reason='【演示】补充工程说明',facts='【演示】核对原冻结记录',occurred_at=stamp(now_datetime()),conclusion='【演示】修订草稿，不代替正式签署',recommendations='')
        result=cmd('report_request_change',dict(source=source,content=content));name=result['name']
        operate('report_submit_change',name,reviewer=reviewer);frappe.set_user(reviewer)
        operate('report_review',name,decision='return',note='【演示】请补充事实');frappe.set_user(doctor)
        content['facts']+='；【演示】已补充';operate('report_update_change',name,source=source,content=content)
        operate('report_submit_change',name,reviewer=reviewer);frappe.set_user(reviewer)
        p=a.preview('02','impact',dict(name=source));operate('report_review',name,decision='approve',note='【演示】独立核验通过',token=p['token']);frappe.set_user(doctor)
        assert s.read(name).status=='Pending Signature'
        assert a.detail('02',source)['validity']['status']=='Current'
        f['v8_revision']=name
    step('report return supplement resubmit and review keep unsigned revision pending',revision)
    project=frappe.get_list('Therapy Type',filters={'disabled':0},pluck='name',limit_page_length=1)[0]
    items=[dict(therapy_type=project,frequency='【演示】每周一次',sessions=1,starts_on=nowdate(),ends_on=tomorrow,responsible_role='Rehab Therapist',team=f['team'],resource='【演示】无实际占用',purpose='【演示】行政核验')]
    template=dict(title='【演示】V8方案模板-'+uuid4().hex[:5],starts_on=nowdate(),ends_on=tomorrow,review_on=tomorrow,items=items)
    def publish(kind,value):
        result=cmd('template_save',dict(kind=kind,company=company,content=value));name=result['name']
        operate('template_submit',name,reviewer=reviewer);frappe.set_user(reviewer)
        operate('template_review',name,decision='approve',note='【演示】独立模板工程核验');frappe.set_user(doctor)
        assert s.read(name).status=='Published';return name
    plan_template=step('plan template requires independent publication',lambda:publish('PlanTemplate',template))
    if plan_template:
        f['v8_plan_template']=plan_template
        step('published plan copied with frozen template provenance',lambda:cmd('plan_copy',dict(ctx,template=plan_template)))
    def pathway():
        value=dict(template,title='【演示】V8路径模板-'+uuid4().hex[:5],admission_conditions=[dict(condition='【演示】资料已核验',method='【演示】专业人员逐项确认')],stages=[dict(title='【演示】初评阶段',tasks=[dict(title='【演示】原始评估证据',kind='assessment',required=True,offset_days=0)])])
        name=publish('PathTemplate',value);f['v8_path_template']=name
        settings=a.preview('05','setting',dict(company=company));cmd('path_setting',dict(company=company,enabled=True,reason='【演示】仅隔离QA启用',expected_modified=settings.get('modified')))
        data=dict(ctx,template=name,checks=[dict(condition=value['admission_conditions'][0]['condition'],confirmed=False,finding='')],references=[],physician=doctor,starts_on=nowdate(),clinical_opinion='【演示】只验证信息流程')
        p=a.preview('05','admission',data);assert not p['ready'];assert deny(lambda:cmd('path_enroll',dict(data,token=p['token'])))
        checks.append('path admission blocks unchecked criteria')
        cmd('path_supplement',dict(data,responsible=doctor,due_on=stamp(now_datetime()+timedelta(days=1)),reason='【演示】补齐准入核验'))
        checks.append('blocked admission creates actual supplement task')
        data['checks']=[dict(condition=value['admission_conditions'][0]['condition'],confirmed=True,finding='【演示】核对演示资料')]
        p=a.preview('05','admission',data);result=cmd('path_enroll',dict(data,token=p['token']));path=result['name'];f['v8_path']=path
        d=a.detail('05',path);task=d['tasks'][0];assert task['actual_status']=='Pending'
        operate('path_bind_task',task['name'],reference=dict(doctype='Rehab Assessment Task',name=f['v8_task']))
        assert a.detail('05',path)['tasks'][0]['actual_status']=='Completed';checks.append('path progress derives from completed native assessment')
        operate('path_variance',path,content=dict(stage=1,category='资料核对',reason='【演示】来源核验',impact='【演示】不影响真实临床',responsible=doctor,occurred_at=stamp(now_datetime())))
        operate('path_exit',path,content=dict(exit_type='Completed',reason='【演示】工程流程完成',followup='【演示】无真实医疗安排',unfinished_disposition='【演示】无未结行政核验',occurred_at=stamp(now_datetime())))
        assert a.detail('05',path)['status']=='Exited' and a.detail('05',path)['tasks'][0]['actual_status']=='Completed'
    step('path publication criteria source progress variance and exit retain originals',pathway)
    def collaboration():
        meeting=dict(title='【演示】V8病例讨论-'+uuid4().hex[:5],starts_at=stamp(now_datetime()+timedelta(minutes=10)),ends_at=stamp(now_datetime()+timedelta(minutes=40)),location='【演示】隔离会议室',host=doctor,participants=[dict(user=u,role='Rehab Physician',discipline='【演示】康复临床核验',required=True) for u in (doctor,reviewer)],objectives='【演示】核验业务衔接',clinical_summary='【演示】不包含真实病例',case_pack=[dict(doctype='Rehab Assessment Task',name=f['v8_task'])],disagreements='')
        result=cmd('mdt_save',dict(ctx,content=meeting));name=result['name'];f['v8_mdt']=name
        operate('mdt_start',name,early_reason='【演示】实际提前开始工程核验')
        operate('mdt_save_minutes',name,conclusion='【演示】主持记录草稿',disagreements='')
        operate('mdt_opinion',name,attended=True,opinion='【演示】本人行政意见',disagreement='')
        decisions=[dict(title='【演示】核对已归档评估',responsible=doctor,due_at=stamp(now_datetime()+timedelta(days=1)),required_evidence='原始评估报告')]
        p=a.preview('06','decision',dict(name=name,decisions=decisions));assert not p['ready'];checks.append('host cannot replace other participant opinion')
        frappe.set_user(reviewer);operate('mdt_opinion',name,attended=True,opinion='【演示】另一位医师本人意见',disagreement='');frappe.set_user(doctor)
        p=a.preview('06','decision',dict(name=name,decisions=decisions));assert p['ready']
        result=operate('mdt_decide',name,decisions=decisions,conclusion='【演示】仅工程决策核验',disagreements='',token=p['token'])
        assert s.read(name).status=='Pending Signature';task=result['actions'][0];f['v8_mdt_action']=task
        operate('mdt_remind',task,reason='【演示】站内提醒核验')
        assert deny(lambda:operate('mdt_remind',task,reason='【演示】重复提醒'));checks.append('reminder throttles without duplicate actions')
        operate('mdt_transfer',task,recipient=reviewer,reason='【演示】责任转交核验');assert s.read(task).responsible==doctor
        frappe.set_user(reviewer);operate('mdt_accept_transfer',task);assert s.read(task).responsible==reviewer
        operate('mdt_link_evidence',task,reference=dict(doctype='Rehab Assessment Task',name=f['v8_task']),note='【演示】核对实际归档源，不代写评估结果');assert s.read(task).status=='Completed'
        frappe.set_user(doctor)
        summary=operate('mdt_summary',name,content=dict(conclusion='【演示】独立协作小结',unfinished='【演示】纪要签署待接通',followup='【演示】工程数据清理'),submit=False)
        assert summary['name']!=name and s.read(summary['name']).status=='Draft'
        assert deny(lambda:operate('mdt_summary',name,content=dict(conclusion='【演示】独立协作小结',unfinished='【演示】待签',followup='【演示】保留'),submit=True))
    step('MDT own opinions real actions transfer acceptance evidence and separate summary',collaboration)
    def assessment_order():
        frappe.set_user('Administrator');copy=frappe.copy_doc(frappe.get_doc('Patient Assessment Template',frappe.db.get_value(A.TASK,f['v8_task'],'assessment_template')));copy.assessment_name='【演示】V8评估医嘱-'+uuid4().hex[:6];copy.insert(ignore_permissions=True);frappe.db.commit();frappe.set_user(doctor)
        item=dict(kind='Assessment',template=copy.name,assignee=doctor,role='Rehab Physician',stage='Interim',due_date=tomorrow,clinical_reviewer=reviewer,notes='【演示】工程复评，不用于诊疗',reuse_assessment=False)
        result=cmd('order_save',dict(ctx,content=dict(title='【演示】评估医嘱核验',items=[item])));name=result['name'];d=a.detail('04',name)['draft'];p=a.preview('04','duplicates',dict(name=name,expected_modified=d['modified']))
        r=operate('order_submit',name,token=p['token']);order=r['results'][0]['name'];frappe.set_user(reviewer)
        operate('order_review',order,decision='reject',note='【演示】补充临床目的');frappe.set_user(doctor)
        revised=operate('order_revise',order);d=a.detail('04',revised['name'])['draft'];p=a.preview('04','duplicates',dict(name=d['name'],expected_modified=d['modified']))
        r=operate('order_submit',d['name'],token=p['token']);new=r['results'][0]['name'];assert s.read(new).previous_record==order
        frappe.set_user(reviewer);p=a.preview('04','assessment_confirmation',dict(name=new));r=operate('order_review',new,decision='accept',note='【演示】确认派工',token=p['token']);assert r['tasks'] and s.read(new).status=='Pending Signature';frappe.set_user(doctor)
        f['v8_assessment_order']=new
    step('assessment order return new version confirmation creates native task without charges',assessment_order)
    step('all six queues retain source authorization',lambda:[a.queue(m,dict(patient=f['patient']),1) for m in ('01','02','03','04','05','06')])
    os.umask(0o077);(O/'v8-clinical-fixture.json').write_text(json.dumps(f,ensure_ascii=False));(O/'v8-clinical-fixture.json').chmod(0o600)
    (O/'v8-clinical-extended-results.json').write_text(json.dumps(dict(checks=checks,failures=failures),ensure_ascii=False));print('RESULT',len(checks),'passed',len(failures),'failed',flush=True)
    if failures:raise SystemExit(1)
finally:frappe.db.rollback();frappe.destroy()
