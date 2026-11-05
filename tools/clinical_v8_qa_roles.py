"""Explicit item collaboration and clinical source revocation; synthetic QA only."""
import json,os,secrets,traceback
from pathlib import Path
from uuid import uuid4
from copy import deepcopy
import frappe,rehab
from frappe.utils import nowdate,add_days,now_datetime
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(O/'v6-candidate')
frappe.init('test_rehab_outday_20261101');frappe.connect();checks=[]
try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import clinical_v8_api as a,clinical_v8_store as s,assessment_api as A
    f=json.loads((O/'v8-clinical-fixture.json').read_text());doctor=f['users']['doctor']['user'];reviewer=f['users']['receiver']['user']
    frappe.set_user('Administrator');nurse='qa_v8_nurse_20261105@example.invalid';pwd=f['users'].get('nurse',{}).get('password') or secrets.token_urlsafe(30)
    roles=['Rehab Nurse']+[r for r in ('Nursing User',) if frappe.db.exists('Role',r)]
    if not frappe.db.exists('User',nurse):frappe.get_doc(dict(doctype='User',email=nurse,first_name='【演示】陈护士',enabled=1,user_type='System User',send_welcome_email=0,roles=[dict(role=r) for r in roles])).insert(ignore_permissions=True)
    from frappe.utils.password import update_password
    update_password(nurse,pwd,logout_all_sessions=True);frappe.db.commit();frappe.clear_cache(user=nurse)
    f['users']['nurse']=dict(user=nurse,password=pwd,label='【演示】陈护士')
    frappe.set_user(doctor);frappe.local.session.data.csrf_token='qa-internal-only'
    cmd=lambda action,data:a.command(action,str(uuid4()),frappe.as_json(data))
    def yes(label,value):assert value,label;checks.append(label);print('PASS',label,flush=True)
    def deny(fn):
        try:fn()
        except (frappe.ValidationError,frappe.PermissionError):frappe.clear_messages();return True
        return False
    ctx=dict(patient=f['patient'],encounter=f['encounter'],episode=f['episode'])
    scale=frappe.db.get_value(A.TASK,f['v8_task'],'assessment_template')
    assignment=dict(patients=[ctx],assignments=[dict(template=scale,assignee=doctor,role='Rehab Physician')],stage='Final',due_date=add_days(nowdate(),1))
    p=a.preview('01','assignment',assignment);result=cmd('assessment_assign',dict(assignment,token=p['token']));task=result['results'][0]['tasks'][0]['name'];cmd('assessment_start',dict(name=task,episode=f['episode']));w=a.detail('01',task)
    cmd('assessment_delegate',dict(name=task,expected_modified=w['workspace_record']['modified'],responsibilities=[dict(idx=2,user=nurse,role='Rehab Nurse')]))
    frappe.db.commit();frappe.set_user(nurse)
    yes('delegated nurse has no physician manager or system manager role',not s.roles()&{'Physician','Rehab Physician','Rehab Manager','System Manager'})
    w=a.detail('01',task);yes('explicit nurse item is readable with exact responsibility',[2]==w['editable_items'])
    yes('delegation does not grant native assessment write',not A.task_permission(A._read_task(task),'write'))
    yes('delegated assessment appears in scoped task queue',any(r['name']==task for r in a.queue('01',dict(patient=f['patient'],view='all'))['rows']))
    content={k:w['content'][k] for k in ('answers','conclusion','recommendations','problem','goal','review_on','observed_at','notes')};content=deepcopy(content)
    content['answers'][1]=dict(idx=2,state='Answered',score=1,reason='')
    def save(value):
        fresh=a.detail('01',task);return cmd('assessment_save',dict(name=task,expected_modified=fresh['workspace_record']['modified'],native_modified=fresh['task']['modified'],content=value))
    save(content);frappe.db.commit();yes('nurse saves own item without native owner write',a.detail('01',task)['content']['answers'][1]['actor']==nurse)
    bad=deepcopy(content);bad['answers'][0]=dict(idx=1,state='Answered',score=0,reason='');yes('nurse cannot record physician item',deny(lambda:save(bad)))
    bad=deepcopy(content);bad['conclusion']='【演示】不允许护士代写医师结论';yes('nurse cannot substitute physician conclusion',deny(lambda:save(bad)))
    frappe.set_user(doctor);w=a.detail('01',task);content=deepcopy(w['content']);content={k:content[k] for k in ('answers','conclusion','recommendations','problem','goal','review_on','observed_at','notes')}
    bad=deepcopy(content);bad['answers'][1]=dict(idx=2,state='Answered',score=0,reason='');yes('task owner cannot silently replace delegated nurse score',deny(lambda:save(bad)))
    content['answers'][0]=dict(idx=1,state='Answered',score=0,reason='');save(content);frappe.db.commit();f['v8_edit_task']=task
    yes('actual recording attribution remains on both professional items',set(r['actor'] for r in a.detail('01',task)['content']['answers'])=={doctor,nurse})
    # A separate own task stays editable for real browser offline/conflict acceptance.
    frappe.set_user('Administrator');copy=frappe.copy_doc(frappe.get_doc('Patient Assessment Template',scale));copy.assessment_name='【演示】V8离线核验-'+uuid4().hex[:6];copy.insert(ignore_permissions=True);frappe.db.commit();frappe.set_user(doctor)
    assignment['assignments'][0]['template']=copy.name
    assignment['assignments']=[dict(template=copy.name,assignee=reviewer,role='Rehab Physician')]
    p=a.preview('01','assignment',assignment);r=cmd('assessment_assign',dict(assignment,token=p['token']));other=r['results'][0]['tasks'][0]['name']
    frappe.set_user(reviewer);cmd('assessment_start',dict(name=other,episode=f['episode']));frappe.db.commit();f['v8_browser_task']=other
    os.umask(0o077);(O/'v8-clinical-fixture.json').write_text(json.dumps(f,ensure_ascii=False));(O/'v8-clinical-fixture.json').chmod(0o600)
    (O/'v8-clinical-role-results.json').write_text(json.dumps(dict(checks=checks,failures=[]),ensure_ascii=False));print('RESULT',len(checks),'passed 0 failed',flush=True)
finally:frappe.db.rollback();frappe.destroy()
