"""Real version, future-stop, immutable-file and void-report acceptance. QA site only."""
import json,os
from pathlib import Path
from uuid import uuid4
from datetime import timedelta
import frappe,rehab
from frappe.utils import now_datetime,nowdate,add_days
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(O/'v6-candidate')
frappe.init('test_rehab_outday_20261101');frappe.connect();checks=[]
try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import clinical_v8_api as a,clinical_v8_store as s,clinical_v8_reports as reports,treatment_hold_api as H,assessment_api as A
    f=json.loads((O/'v8-clinical-fixture.json').read_text());doctor=f['users']['doctor']['user'];reviewer=f['users']['receiver']['user'];frappe.set_user(doctor);frappe.local.session.data.csrf_token='qa-internal-only'
    def yes(label,value):assert value,label;checks.append(label);print('PASS',label,flush=True)
    def deny(fn):
        try:fn()
        except (frappe.PermissionError,frappe.ValidationError):frappe.clear_messages();return True
        return False
    cmd=lambda action,data:a.command(action,str(uuid4()),frappe.as_json(data))
    def act(action,name,**values):return cmd(action,dict(name=name,expected_modified=str(frappe.db.get_value(s.RECORD,name,'modified')),**values))
    # Reuse the isolated published template; there is no current active path after the exit test.
    ctx=dict(patient=f['patient'],encounter=f['encounter'],episode=f['episode']);template=a.detail('05',f['v8_path_template'])
    data=dict(ctx,template=template['name'],checks=[dict(condition=r['condition'],confirmed=True,finding='【演示】逐项复核') for r in template['content']['admission_conditions']],references=[dict(task_key='1:1',reference=dict(doctype='Rehab Assessment Task',name=f['v8_task']))],physician=doctor,starts_on=nowdate(),clinical_opinion='【演示】仅工程调整验证')
    p=a.preview('05','admission',data);path=cmd('path_enroll',dict(data,token=p['token']))['name'];old=a.detail('05',path)
    proposal=dict(reason='【演示】未来阶段调整',effective_at=str((now_datetime()+timedelta(hours=2)).replace(microsecond=0)),stages=[dict(title='【演示】新阶段',tasks=[dict(title='【演示】内容已改变的评估任务',kind='assessment',required=True,offset_days=1)])])
    p=a.preview('05','impact',dict(name=path,content=proposal));new=act('path_adjust',path,content=proposal,reviewer=reviewer,token=p['token'])['name'];frappe.set_user(reviewer)
    act('path_review',new,decision='return',note='【演示】补充调整依据');frappe.set_user(doctor)
    proposal['reason']+='；已补充';p=a.preview('05','impact',dict(name=path,content=proposal));act('path_adjust',new,content=proposal,reviewer=reviewer,token=p['token']);frappe.set_user(reviewer)
    act('path_review',new,decision='approve',note='【演示】独立审核未来安排');frappe.set_user(doctor)
    revised=a.detail('05',new)
    yes('approved future path keeps original active until effective time',revised['status']=='Scheduled' and a.detail('05',path)['status']=='Effective')
    yes('changed stage definition never reinterprets old completed task',revised['tasks'][0]['actual_status']=='Pending' and revised['tasks'][0]['definition']['reference'] is None)
    from rehab import clinical_v8_activation
    old_clock=clinical_v8_activation.now_datetime;clinical_v8_activation.now_datetime=lambda:now_datetime()+timedelta(hours=3)
    try:clinical_v8_activation.tick()
    finally:clinical_v8_activation.now_datetime=old_clock;frappe.set_user(doctor)
    yes('scheduler activates only independently approved due path revision',a.detail('05',new)['status']=='Effective' and a.detail('05',path)['status']=='Superseded')
    f['v8_adjusted_path']=new
    # A real native order remains blocked for treatment but can receive a future clinical stop.
    order=a.detail('04',f['v8_order']);at=str((now_datetime()+timedelta(hours=1)).replace(microsecond=0));data=dict(name=order['name'],expected_modified=order['modified'],effective_at=at,reason='【演示】未来停止工程验证',evidence='【演示】临床主管明确核对')
    p=a.preview('04','stop',data);r=cmd('order_stop',dict(data,token=p['token']));native=frappe.get_doc('Rehab Order',order['name'])
    yes('future stop does not retroactively stop current native order',not H.order_stopped(native) and H.order_stopped(native,include_scheduled=True))
    # The raw private file route must never bypass patient/source rechecks.
    output=s.read(f['v8_output']);value=json.loads(output.content_json);file=frappe.get_doc('File',value['file'])
    yes('generic private file access is denied even to output owner',not file.has_permission('read'))
    yes('output attachment cannot be modified or made public',deny(lambda:frappe.get_doc('File',file.name).save(ignore_permissions=True)))
    yes('output physical link cannot be copied into another File',deny(lambda:frappe.get_doc(dict(doctype='File',file_url=file.file_url,is_private=1)).insert(ignore_permissions=True)))
    reports.download(output.name);yes('controlled download succeeds after live source authorization',bool(frappe.local.response.filecontent));frappe.local.response.clear()
    # Generate actual Code128 output, watermarked as never effective; no signature/execution fabricated.
    r=cmd('order_print',dict(name=order['name'],expected_modified=order['modified'],copies=1,printer='【演示】QA虚拟打印机',reason='【演示】受控历史输出核验',historical=True,format='html'))
    yes('historical barcode output is explicit and private',s.read(r['name']).status=='Prepared')
    # Revoke current clinical roles, verify denial logging contains no patient snapshot, then restore exactly.
    before=sorted(s.roles()&{'Rehab Physician','Rehab Clinical Reviewer','Rehab Manager','Rehab Therapist','Rehab Nurse'})
    frappe.db.commit();frappe.set_user('Administrator');user=frappe.get_doc('User',doctor);user.remove_roles(*before);frappe.db.commit();frappe.clear_cache(user=doctor);frappe.set_user(doctor)
    try:
        yes('revoked clinical roles deny source-protected output download',deny(lambda:reports.download(output.name)))
        event=frappe.get_all(s.EVENT,filters={'record':output.name,'action':'Output Download Denied'},fields=['snapshot_json'],order_by='creation desc',limit_page_length=1)
        yes('revocation denial audit does not require or leak patient fields',event and event[0].snapshot_json=='{}')
    finally:
        frappe.set_user('Administrator');frappe.get_doc('User',doctor).add_roles(*before);frappe.db.commit();frappe.clear_cache(user=doctor);frappe.set_user(doctor)
    content=dict(change_type='Void',reason='【演示】工程标记作废核验',facts='【演示】只影响隔离演示报告',occurred_at=str(now_datetime().replace(microsecond=0)))
    r=cmd('report_request_change',dict(source=f['v8_task'],content=content));name=r['name'];act('report_submit_change',name,reviewer=reviewer);frappe.set_user(reviewer)
    p=a.preview('02','impact',dict(name=f['v8_task']));act('report_review',name,decision='approve',note='【演示】独立核对保留历史',token=p['token']);frappe.set_user(doctor)
    yes('approved void preserves native frozen original and full answers',a.detail('02',f['v8_task'])['validity']['status']=='Voided' and frappe.db.get_value(A.TASK,f['v8_task'],'status')=='Completed')
    yes('voided report cannot be used as a new completed source',deny(lambda:s.evidence(dict(doctype=A.TASK,name=f['v8_task']),f['patient'],f['encounter'],True)))
    yes('frozen MDT pack flags later void without overwriting original',any(r['changed'] for r in a.detail('06',f['v8_mdt'])['case_pack']))
    yes('output generated before void requires regeneration',deny(lambda:reports.download(output.name)))
    frappe.db.commit();os.umask(0o077);(O/'v8-clinical-fixture.json').write_text(json.dumps(f,ensure_ascii=False));(O/'v8-clinical-fixture.json').chmod(0o600)
    (O/'v8-clinical-guard-results.json').write_text(json.dumps(dict(checks=checks,failures=[]),ensure_ascii=False));print('RESULT',len(checks),'passed 0 failed',flush=True)
finally:frappe.db.rollback();frappe.destroy()
