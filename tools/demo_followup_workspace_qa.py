"""Native workflow and receipt regression; scratch writes always roll back."""
from contextlib import contextmanager
from datetime import timedelta
import json
from pathlib import Path
from uuid import NAMESPACE_URL,uuid4,uuid5

import frappe
from frappe.utils import add_days,nowdate,now_datetime


def run():
    from rehab import followup_api as F,followup_workspace_api as A
    from demo_followup_workspace_seed import DATASET,NOTE,COMPANY,Seed
    state=json.loads(Path(frappe.get_site_path('private/files/rehab-demo-followup-workspace')+'/'+DATASET+'-state.json').read_text())
    name=lambda k:state['objects'][k]
    checks=[]
    @contextmanager
    def acting(user):
        original=frappe.session.user;frappe.set_user(user)
        try:yield
        finally:frappe.set_user(original)
    def check(label,condition=True):
        assert condition,label
        checks.append(label);print(json.dumps(dict(verified=label)),flush=True)
    def reject(label,fn,contains=None):
        point='followup_regression_'+uuid4().hex[:12];frappe.db.savepoint(point)
        try:fn()
        except (frappe.ValidationError,frappe.PermissionError) as error:
            if contains:assert contains in str(error),(label,str(error))
            frappe.db.rollback(save_point=point);frappe.clear_messages();check(label)
        else:raise AssertionError('Expected rejection: '+label)
    with acting('Administrator'):
        for view in ('plans','admissions','templates','tasks','records','commands'):
            q=A.queue(view,dict(company=COMPANY),1)
            check('actual scoped '+view+' directory has at least fifty rows and native paging',q['total']>=50 and len(q.get('rows',q.get('plans',q.get('admissions',[]))))==30)
        body=dict(company=COMPANY,title='【演示】可编辑随访模板 001',followup_type=DATASET+'-DRAFT',rules=Seed().config(0),reference=NOTE+' 供原生表单编辑及停用测试。')
        request=str(uuid5(NAMESPACE_URL,DATASET+':draft-template-0'))
        before=frappe.db.count(F.TEMPLATE)
        result=A.command('create_template',request,body)
        check('same original command returns the retained template without a duplicate',result['target_name']==name('draft-template-0') and frappe.db.count(F.TEMPLATE)==before)
        reject('same request cannot substitute another clinical template body',lambda:A.command('create_template',request,dict(body,title='【演示】不同内容')))
        reject('generic insert cannot manufacture a successful workspace receipt',lambda:frappe.get_doc(dict(doctype=A.COMMAND,identity_key='fake',actor='Administrator',request_id='fake-request',action='create_template')).insert(ignore_permissions=True))
        receipt=frappe.get_doc(A.COMMAND,A.request_key(request))
        reject('generic writes cannot rewrite an original receipt',lambda:receipt.save(ignore_permissions=True))
    with acting(state['users']['nurse']):
        progress=F.get_plan(name('active-plan-0'))['progress']
        check('one successful node does not hide the two outstanding nodes',progress['Completed']==1 and progress['Pending']==2)
        unanswered=F.get_record(name('unanswered-record-0'))
        success=F.get_record(name('completed-record-0'))
        check('unanswered attempt remains a distinct submitted unsuccessful contact',unanswered['record']['status']=='Submitted' and unanswered['values']['outcome']=='NoAnswer')
        check('explicit false answers survive native submission',success['values']['answers']['qsoftware_yes'] is False)
        check('native follow-up records never claim hospital CA verification',success['record']['signature_status']=='Not Connected')
        draft=F.get_record(name('editable-record-0'));original=frappe.db.get_value(F.RECORD,name('editable-record-0'),'record_json')
        reject('future real-contact time is blocked even in a draft',lambda:A.command('save_record',str(uuid4()),dict(followup_task=draft['record']['followup_task'],name=draft['record']['name'],expected_modified=str(draft['record']['modified']),values=dict(draft['values'],performed_at=str(now_datetime()+timedelta(days=1))))))
        check('rejected future contact leaves the saved input intact',frappe.db.get_value(F.RECORD,name('editable-record-0'),'record_json')==original)
        reject('archived clinical record cannot be discarded',lambda:A.command('discard_record',str(uuid4()),dict(name=success['record']['name'],expected_modified=str(success['record']['modified']),reason=NOTE)))
    with acting(state['users']['doctor']):
        current=F.get_plan(name('active-plan-0'));doc=current['plan'];policy=current['policy']
        reject('plan revision cannot overwrite an outstanding record draft',lambda:A.command('update_plan',str(uuid4()),dict(name=doc['name'],expected_modified=str(doc['modified']),title=doc['title'],starts_on=str(doc['starts_on']),assigned_to=doc['assigned_to'],assigned_role=doc['assigned_role'],rules=policy['rules'],reference=policy['reference'],contact_basis=doc['contact_basis'],template=policy['template']['name'],reason=NOTE)),contains='草稿')
        reject('pending follow-ups cannot be relabelled as a completed course',lambda:A.command('close_plan',str(uuid4()),dict(name=doc['name'],expected_modified=str(doc['modified']),action='close',reason=NOTE)))
        task=F.get_task(name('task-0-1'))['task']
        reject('a drafted node cannot be silently deferred',lambda:A.command('change_task',str(uuid4()),dict(name=task['name'],expected_modified=str(task['modified']),action='reschedule',due_on=add_days(nowdate(),4),reason=NOTE)),contains='草稿')
    point='native_reassignment';frappe.db.savepoint(point)
    with acting(state['users']['doctor']):
        task=F.get_task(name('task-0-2'))['task']
        A.command('change_task',str(uuid4()),dict(name=task['name'],expected_modified=str(task['modified']),action='reassign',assigned_to=state['users']['second_nurse'],assigned_role='Rehab Nurse',reason=NOTE))
    with acting(state['users']['nurse']):reject('former performer loses access to the reassigned node',lambda:F.get_task(name('task-0-2')))
    with acting(state['users']['second_nurse']):check('qualified new performer receives the actual node',F.get_task(name('task-0-2'))['capabilities']['can_record'])
    frappe.db.rollback(save_point=point)
    point='native_contact_withdrawal';frappe.db.savepoint(point)
    with acting(state['users']['doctor']):
        doc=F.get_plan(name('active-plan-0'))['plan']
        value=A.command('close_plan',str(uuid4()),dict(name=doc['name'],expected_modified=str(doc['modified']),action='withdraw',reason=NOTE))['result']
        check('withdrawal stops only the current plan and cancels its pending tasks',value['plan']['status']=='Terminated' and not value['plan']['contact_allowed'] and value['progress']['Cancelled']==2)
        check('withdrawal retains and explicitly discards the unfinished draft',F.get_record(name('editable-record-0'))['record']['status']=='Discarded')
        check('withdrawal preserves the prior submitted result',F.get_record(name('completed-record-0'))['record']['status']=='Submitted')
    frappe.db.rollback(save_point=point)
    with acting(state['users']['doctor']):check('scratch workflow changes restore original active data',F.get_plan(name('active-plan-0'))['plan']['status']=='Active')
    with acting(state['users']['second_nurse']):
        request=str(uuid5(NAMESPACE_URL,DATASET+':active-plan-0'))
        check('another account cannot retrieve an original actor receipt',not A.receipt(request)['found'])
    return dict(passed=True,checks=checks,count=len(checks),site=frappe.local.site,scratch_changes_rolled_back=True,actual_patient_contact=False,outbound_messages=False)


if __name__=='__main__':
    frappe.init('test_rehab_adminv11_20261106');frappe.connect()
    try:print(json.dumps(run()),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
