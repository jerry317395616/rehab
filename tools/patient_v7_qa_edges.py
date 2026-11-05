"""Authorization changes, duplicate handoffs, course closure and outpatient fixtures."""
import json,traceback
from pathlib import Path
from uuid import uuid4
import frappe,rehab
from frappe.utils import nowdate,now_datetime,add_days
OPS=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(OPS/'v6-candidate')
frappe.init('test_rehab_outday_20261101');frappe.connect();checks=[];failures=[]
def assert_that(v):assert v
def step(label,fn):
    try:
        value=fn();frappe.db.commit();checks.append(label);print('PASS',label,flush=True);return value
    except Exception:
        frappe.db.rollback();failures.append(label);traceback.print_exc();print('FAIL',label,flush=True)
def denied(fn):
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError):frappe.clear_messages();return
    raise AssertionError('Expected a controlled authorization or clinical denial')
try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import patient_v7_api as a,patient_episode_api as E
    f=json.loads((OPS/'v7-patient-fixture.json').read_text());doctor=f['users']['doctor']['user'];ordinary='qa_v7_transfer_20261105@example.invalid'
    frappe.set_user('Administrator')
    if not frappe.db.exists('User',ordinary):
        frappe.get_doc(dict(doctype='User',email=ordinary,first_name='【演示】非康复管理岗转交核验',enabled=1,user_type='System User',send_welcome_email=0,
            roles=[dict(role=r) for r in ('System Manager','Healthcare Administrator','Physician','Rehab Therapist')])).insert(ignore_permissions=True)
    frappe.db.commit();frappe.clear_cache(user=ordinary)
    frappe.set_user(doctor);frappe.local.session.data.csrf_token='qa-internal-call-only'
    def cmd(action,data,request=None):return a.command(action,request or str(uuid4()),a.serial(data))
    step('native admission number quick search',lambda:assert_that(any(r['encounter_key']==f['encounter'] for r in a.patients('current',{'company':f['company'],'search':f['encounter'][3:]})['rows'])))
    data=dict(patient=f['patient'],encounter=f['encounter'],recipient=ordinary,target_department='【演示】康复医学科',content=dict(reason='【演示】同问题重复核对',clinical_question='【演示】重复转介核验-'+uuid4().hex[:8],contact='【演示】申请科室',expected_at=add_days(nowdate(),1)+' 15:00:00'))
    draft=cmd('referral_draft',data);
    original=cmd('referral_submit',{**data,'draft_operation':draft['operation']});
    step('submitted draft leaves pending workspace but keeps audit versions',lambda:assert_that(not any(r['name']==draft['operation'] for r in a.drafts(f['patient'],f['encounter']))));duplicate=step('same visit and clinical question reuses unfinished referral',lambda:cmd('referral_submit',data))
    if duplicate:step('duplicate referral does not create another clinical request',lambda:assert_that(duplicate['name']==original['name'] and duplicate['reused']))
    frappe.db.commit();frappe.set_user(ordinary);current=a.referral_detail(original['name']);req=str(uuid4())
    moved=step('nonmanager actual recipient can transfer safely',lambda:cmd('referral_transfer',dict(name=current['name'],expected_modified=current['modified'],recipient=doctor,target_department=current['target_department'],reason='【演示】转给新的实际接收人'),req))
    if moved:
        step('former recipient no longer reads transferred referral',lambda:denied(lambda:a.referral_detail(current['name'])))
        step('former recipient retains only own minimal transfer receipt',lambda:assert_that(a.receipt(req)['transferred']))
    frappe.set_user(doctor)
    jobs=a.export_jobs()['rows'];assert jobs
    export=jobs[0]['name'];before=frappe.db.count(a.OPERATION,{'action':'screen_download_denied','actor':doctor})
    try:
        frappe.set_user('Administrator');user=frappe.get_doc('User',doctor);assert user.first_name.startswith('【演示】');user.remove_roles('Physician');frappe.db.commit();frappe.clear_cache(user=doctor)
        frappe.set_user(doctor);frappe.local.response={}
        step('revoked original-source permission stops export download',lambda:denied(lambda:a.download_export(export)))
        step('denied export is audited without patient content',lambda:assert_that(frappe.db.count(a.OPERATION,{'action':'screen_download_denied','actor':doctor})==before+1 and not frappe.local.response.get('filecontent')))
    finally:
        frappe.set_user('Administrator');frappe.get_doc('User',doctor).add_roles('Physician');frappe.db.commit();frappe.clear_cache(user=doctor);frappe.set_user(doctor)
    source=next((r for r in a.patients('current',{'company':f['company'],'search':'【演示】'})['rows'] if r['patient']!=f['patient'] and r.get('encounter_key') and r['encounter_key'].startswith('ip:') and not r['episodes']),None)
    assert source
    step('episode context cannot be applied to another patient',lambda:denied(lambda:a.archive(source['patient'],source['encounter_key'],f['episode'])))
    ep=step('separate patient course creation',lambda:cmd('episode_create',dict(patient=source['patient'],encounter_key=source['encounter_key'],title='【演示】结束办理核验',responsible_team=f['team'],responsible_physician=doctor,starts_on=nowdate(),ends_on=add_days(nowdate(),7),indication='【演示】隔离结束流程核对')))
    if ep:
        orders=a.hold_options(source['patient'],source['encounter_key']);order=next((o for o in orders['orders'] if o['status']=='Pending Review' and not any(t['rehab_order']==o['name'] for t in orders['tasks']) and not frappe.db.exists(E.LINK,{'source_name':o['name'],'status':'Active'})),None)
        if not order:
            # A frozen unsigned legacy fixture proves stop/close behavior without
            # manufacturing a valid CA signature or an executable prescription.
            from rehab.state import content_digest
            template=a.hold_options(f['patient'],f['encounter'])['orders'][0]
            native=frappe.get_doc(dict(doctype='Rehab Order',name='QA-V7-STOP-'+uuid4().hex,patient=source['patient'],company=f['company'],care_setting='Inpatient',
                inpatient_record=source['encounter_key'][3:],therapy_type=template['therapy_type'],clinical_department=source['encounter']['department'],clinical_reviewer=doctor,requested_by=doctor,
                sessions_planned=1,start_date=nowdate(),end_date=add_days(nowdate(),3),frequency='【演示】核验',clinical_notes='【演示】仅隔离停止与结束流程核验，禁止执行',
                status='Pending Review',submitted_at=now_datetime(),content_schema='rehab-order-v2',signature_verified=0))
            native.order_digest=content_digest(native);native.db_insert();frappe.db.commit();order=dict(name=native.name)
        step('course links exact original order',lambda:cmd('episode_link',dict(episode=ep['name'],section='orders',source_name=order['name'],evidence='【演示】核对原始就诊与医嘱')))
        blocked=a.close_preview(ep['name']);step('unfinished order blocks course ending',lambda:assert_that(not blocked['can_close']))
        stop=a.stop_preview(source['patient'],source['encounter_key'],order['name'])
        step('stop treatment preserves original clinical order and history',lambda:cmd('stop_order',dict(patient=source['patient'],encounter=source['encounter_key'],rehab_order=order['name'],reason='【演示】原医嘱后续治疗结束核对',clinical_reference='【演示】无实际执行，结束待办核验',token=stop['token'])))
        preview=a.close_preview(ep['name']);detail=a.episode_detail(ep['name'])
        ended=step('course ends only after required checks with retained work',lambda:cmd('episode_close',dict(name=ep['name'],expected_modified=detail['episode']['modified'],token=preview['token'],reason='【演示】结束前实际核对已完成',closed_on=nowdate(),goal_evaluation='【演示】未开展治疗，核对结束，不作疗效结论',future_disposition='【演示】本疗程无未执行任务，其他未关联来源不受本次结束影响')))
        if ended:
            step('ended course retains original sources and finance responsibility',lambda:assert_that(ended['status']=='Closed' and len(ended['retained'])>=4 and a.episode_detail(ep['name'])['links']))
            step('ended course cannot create another assessment',lambda:denied(lambda:a.episode_assignment_preview(ep['name'],[],nowdate())))
    history=a.patients('history',{'company':f['company']})['rows'];assert history
    discharged=history[0];handoff=step('discharge followup context retains original visit',lambda:a.followup_context(discharged['patient'],discharged['encounter_key']))
    if handoff:
        templates=handoff['options']['templates']
        if not templates:
            from rehab import followup_api as F
            rules=dict(schema='rehab-followup-v1',mode='Fixed',interval_days=7,repeat_count=1,nodes=[],questions=[dict(key='q_contact',label='【演示】是否便于后续联系（本次不实际联系）',kind='YesNo',required=True,choices=[])])
            value=F.create_template(f['company'],'【演示】V7随访流程核验','【演示】流程核验',rules,'【演示】仅隔离测试流程，不提供诊疗建议',str(uuid4()))
            frappe.db.commit();frappe.set_user(f['users']['receiver']['user']);row=value['template'];F.change_template(row['name'],str(row['modified']),'publish','【演示】独立核对行政联系字段');frappe.db.commit();frappe.set_user(doctor)
            handoff=a.followup_context(discharged['patient'],discharged['encounter_key']);templates=handoff['options']['templates'];assert templates
        follow=step('discharge followup creates draft or reuses existing plan',lambda:cmd('followup_create',dict(patient=discharged['patient'],encounter=discharged['encounter_key'],title='【演示】出院随访核验',template=templates[0]['name'],starts_on=nowdate(),assigned_to=doctor,assigned_role='Rehab Physician',contact_basis='【演示】仅隔离草稿核验，未授权实际联系')))
        if follow:step('same discharge reuses effective followup without duplicate plan',lambda:assert_that(cmd('followup_create',dict(patient=discharged['patient'],encounter=discharged['encounter_key'],title='【演示】重复随访核验',template=templates[0]['name'],starts_on=nowdate(),assigned_to=doctor,assigned_role='Rehab Physician',contact_basis='【演示】重复核验'))['name']==follow['name']))
    # Native schema source fixture only; no appointment, medical order, charge or signature is created.
    person=frappe.get_doc(dict(doctype='Patient',first_name='【演示】V7当日门诊-'+uuid4().hex[:8],sex='Female',dob='1960-01-01'));person.insert(ignore_permissions=True)
    base=frappe.db.get_value('Patient Encounter',{'company':f['company'],'inpatient_record':['is','not set'],'emergency_record':['is','not set']},'name');assert base
    visit=frappe.copy_doc(frappe.get_doc('Patient Encounter',base));visit.update(dict(patient=person.name,patient_name=person.patient_name,encounter_date=nowdate(),encounter_time=str(now_datetime().time()),inpatient_record=None,emergency_record=None,appointment=None,docstatus=0,status='Open'));visit.db_insert();frappe.db.commit()
    step('today outpatient source appears as its own visit',lambda:assert_that(any(r['encounter_key']=='pe:'+visit.name for r in a.patients('outpatient',{'company':f['company'],'search':person.name})['rows'])))
    step('outpatient census includes actual authorized encounter',lambda:assert_that(a.patients('outpatient',{'company':f['company'],'search':person.name})['outpatient_summary']['encounters']==1))
    step('unselected current visit never merges historical clinical sources',lambda:assert_that(a.archive(person.name,'current')['context_required'] and 'orders' not in a.archive(person.name,'current')))
    step('explicit outpatient archive binds the actual native visit',lambda:assert_that(a.archive(person.name,'pe:'+visit.name)['encounter_key']=='pe:'+visit.name))
    (OPS/'v7-edges-results.json').write_text(json.dumps(dict(checks=checks,failures=failures),ensure_ascii=False));print('RESULT',len(checks),'passed',len(failures),'failed',flush=True)
    if failures:raise SystemExit(1)
finally:frappe.db.rollback();frappe.destroy()
