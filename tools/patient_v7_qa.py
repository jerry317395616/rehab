"""Clinical integration acceptance, restricted to the isolated QA site."""
import json
import os
import traceback
from pathlib import Path
from uuid import uuid4,uuid5,NAMESPACE_URL
import frappe, rehab
from frappe.utils import nowdate, add_days, now_datetime

OPS=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(OPS/'v6-candidate')
frappe.init('test_rehab_outday_20261101');frappe.connect()
checks=[];failures=[]

def assertion(value):
    assert value

def step(label,fn):
    try:
        value=fn();frappe.db.commit();checks.append(label);print('PASS',label,flush=True);return value
    except Exception:
        frappe.db.rollback();failures.append(label);traceback.print_exc();print('FAIL',label,flush=True)

def expect_denied(fn):
    try:fn()
    except (frappe.ValidationError,frappe.PermissionError):frappe.clear_messages();return
    raise AssertionError('Expected a controlled denial')

try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import patient_v7_api as a
    old=json.loads((OPS/'v6-admin-fixture.json').read_text())
    doctor=old['users']['doctor']['user'];recipient=old['users']['reviewer']['user']
    frappe.set_user('Administrator')
    # Native clinical source roles exist only on these named QA workers.
    for user in (doctor,recipient):
        doc=frappe.get_doc('User',user)
        assert doc.first_name.startswith('【演示】')
        doc.add_roles('Physician','Rehab Physician','Rehab Clinical Reviewer','Rehab Manager')
    frappe.db.commit();frappe.clear_cache()
    frappe.set_user(doctor);frappe.local.session.data.csrf_token='qa-internal-call-only'
    company='【演示】康复业务中心'
    rows=a.patients('current',{'company':company,'search':'【演示】'})['rows']
    row=next(r for r in rows if r.get('encounter_key','') and r['encounter_key'].startswith('ip:'))
    patient=row['patient'];encounter=row['encounter_key'];team=next(t for t in a.options()['teams'] if t['company']==company)['name']
    fixture=dict(prefix='QA-V7-PATIENT-20261105',company=company,patient=patient,encounter=encounter,team=team,users=old['users'])
    fixture['users']['receiver']=dict(old['users']['reviewer'])
    def command(action,data,request=None):return a.command(action,request or str(uuid4()),data)
    step('bootstrap: five clinical modules',lambda:assertion(a.bootstrap()['capabilities']['patient_modules']==['01','02','03','04','05']))
    for mode in ('current','outpatient','bedside','history'):
        step('patient list '+mode,lambda mode=mode:a.patients(mode,{'company':company}))
    for tab in ('overview','risks','reports','orders','documents','aftercare','timeline','notes'):
        step('panorama '+tab,lambda tab=tab:a.archive(patient,encounter,tab=tab))
    step('identity and retained aliases',lambda:a.identity(patient))
    request=str(uuid5(NAMESPACE_URL,'v7-course-'+patient));values=dict(patient=patient,encounter_key=encounter,title='【演示】V7完整办理核对',responsible_team=team,responsible_physician=doctor,starts_on=nowdate(),ends_on=add_days(nowdate(),14),indication='【演示】患者中心临床流程验收，非真实诊疗')
    episode=step('course creation',lambda:command('episode_create',values,request))
    if episode:
        fixture['episode']=episode['name']
        step('idempotent course receipt',lambda:assertion(command('episode_create',values,request)['name']==episode['name']))
        step('changed payload replay denied',lambda:expect_denied(lambda:command('episode_create',{**values,'title':'changed'},request)))
        step('duplicate active course denied',lambda:expect_denied(lambda:command('episode_create',values)))
        step('course detail and original history',lambda:a.episode_detail(episode['name']))
        step('course closure checks',lambda:a.close_preview(episode['name']))
    for action,data in [('workspace_draft',dict(patient=patient,encounter=encounter,menu='03',kind='create',values=values)),('access_request',dict(search='【演示】不存在的检索',reason='【演示】调阅流程验收'))]:
        step(action,lambda action=action,data=data:command(action,data))
    step('restore own clinical draft',lambda:a.workspace_draft(patient,encounter,'create'))
    options=step('hold source candidates',lambda:a.hold_options(patient,encounter))
    if options:
        pause=dict(scope_dimension='patient',reason_category='临床观察',reason='【演示】临时观察',clinical_reference='【演示】测试来源',scope_starts_at=str(now_datetime().replace(second=0,microsecond=0)+__import__('datetime').timedelta(minutes=2)),scope_ends_at=str(now_datetime()+__import__('datetime').timedelta(hours=2)))
        preview=step('pause impact preview',lambda:a.hold_preview(patient,encounter,pause))
        if preview:
            held=step('pause confirmed only after preview',lambda:command('pause',dict(patient=patient,encounter=encounter,values=pause,token=preview['token'])))
            if held:
                fixture['hold']=held['name']
                step('actual notification receipts',lambda:a.hold_notifications(held['name']))
                records=a.hold_list(patient,encounter)['rows'];hold=next(h for h in records if h['name']==held['name'])
                resumed=step('resume current resource precheck',lambda:a.hold_preview(patient,encounter,{},held['name']))
                if resumed:step('resume retains all original schedules',lambda:command('resume',dict(patient=patient,encounter=encounter,values={},name=held['name'],expected_modified=str(hold['modified']),reason='【演示】复核后恢复',token=resumed['token'])))
    for kind in ('inpatient','outpatient'):
        queue=step('screening exact authorized cohort '+kind,lambda kind=kind:a.screening_queue(company,kind=kind))
        if queue and queue['rows']:
            case=queue['rows'][0];fixture['screening_case']=dict(kind=kind,name=case['name'])
            step('frozen source evidence '+kind,lambda:a.screening_evidence(kind,case['name']))
    applied=step('referral application',lambda:command('referral_submit',dict(patient=patient,encounter=encounter,recipient=recipient,target_department='【演示】康复医学科',content=dict(reason='【演示】早期康复会诊',clinical_question='【演示】评估功能与介入时机-'+uuid4().hex[:8],contact='【演示】申请医师',expected_at=add_days(nowdate(),1)+' 14:00:00'))))
    if applied:
        fixture['referral']=applied['name'];name=applied['name']
        step('requester reads original referral',lambda:a.referral_detail(name))
        frappe.set_user(recipient)
        detail=a.referral_detail(name)
        returned=step('return required items and due',lambda:command('referral_return',dict(name=name,expected_modified=detail['modified'],reason='【演示】资料待补全',required_items='【演示】补充生命体征',due_on=add_days(nowdate(),1)+' 10:00:00')))
        if returned:
            frappe.set_user(doctor);detail=a.referral_detail(name)
            draft=step('returned request saves an original-number supplementary draft',lambda:command('referral_draft',dict(patient=patient,encounter=encounter,recipient=recipient,target_department=detail['target_department'],content=detail['application'],referral_name=name,expected_modified=detail['modified'])))
            if draft:
                step('supplementary draft preserves patient visit and referral context',lambda:assertion(any(r['name']==draft['operation'] and r['values']['referral_name']==name for r in a.drafts(patient,encounter))))
                step('resubmit keeps original referral number',lambda:command('referral_resubmit',dict(name=name,expected_modified=detail['modified'],content=detail['application'],reason='【演示】已补充实际资料',draft_operation=draft['operation'])))
                step('submitted supplementary draft leaves pending workspace',lambda:assertion(not any(r['name']==draft['operation'] for r in a.drafts(patient,encounter))))
        frappe.set_user(recipient);detail=a.referral_detail(name)
        step('actual recipient accepts',lambda:command('referral_accept',dict(name=name,expected_modified=detail['modified'],responsible_team=fixture['team'],responsible_physician=recipient,expected_receive_at=add_days(nowdate(),1)+' 09:00:00')))
        step('own notifications with no external delivery claim',lambda:a.my_notices())
    frappe.set_user(old['users']['responsible']['user'])
    step('technical role cannot read clinical center',lambda:expect_denied(a.patients))
    frappe.set_user(doctor)
    os.umask(0o077);(OPS/'v7-patient-fixture.json').write_text(json.dumps(fixture,ensure_ascii=False));(OPS/'v7-patient-fixture.json').chmod(0o600)
    (OPS/'v7-integration-results.json').write_text(json.dumps(dict(checks=checks,failures=failures),ensure_ascii=False))
    print('RESULT',len(checks),'passed',len(failures),'failed',flush=True)
    if failures:raise SystemExit(1)
finally:
    frappe.db.rollback();frappe.destroy()


def unused():pass
