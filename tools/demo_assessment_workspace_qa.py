"""Isolated rollback-only regressions for actual assessment entry and permissions."""
import json,sys
from uuid import uuid4
from datetime import timedelta
import frappe
from frappe.utils import now_datetime
from demo_assessment_workspace_seed import Seed,NOTE,COMPANY
from demo_personal_workspace_seed import acting


def run():
    from rehab import assessment_workspace_api as W,assessment_api as A,clinical_v8_assessment as C,clinical_v8_store as S
    s=Seed();checks=[];nurse=s.base.state['users']['nurse-59'];manager=s.base.state['users']['manager'];lead=s.base.state['users']['lead'];task=s.name('planned-59')
    def check(label,value):
        assert value,label;checks.append(label);print('PASS '+label,file=sys.stderr,flush=True)
    def reject(label,fn):
        try:fn()
        except (frappe.PermissionError,frappe.ValidationError,frappe.TimestampMismatchError,frappe.AuthenticationError):frappe.clear_messages()
        else:raise AssertionError(label)
        checks.append(label);print('PASS '+label,file=sys.stderr,flush=True)
    def command(action,body,key=None):return W.command(action,key or str(uuid4()),body)
    def data(name):
        d=W.detail(name);return dict(name=name,expected_modified=d['workspace_record']['modified'] if d['workspace_record'] else None,native_modified=d['task']['modified'],**s.bedside(name))
    fees=frappe.db.count('Rehab Billing Workspace',{'kind':'Fee'});executions=frappe.db.count('Rehab Treatment Execution')
    with acting(manager):
        body=dict(company=COMPANY,patients=[dict(patient=s.base.original('patient-56'),encounter='ip:'+s.base.original('admission-56'),episode=s.base.original('episode-56'))],stage='Final',due_date=s.state['day'],assignments=[dict(template=s.name('template-A'),assignee=s.base.state['users']['nurse-56'],role='Rehab Nurse')],remarks=NOTE)
        p=W.preview('assignment',body);check('an already-linked active assessment is explicitly shown as reused',len(p['rows'][0]['existing'])==1 and p['rows'][0]['new_count']==0)
        r=command('assessment_assign',dict(body,token=p['token']));check('confirming a reused task preserves its existing episode link',r['result']['results'][0]['tasks'][0]['name']==s.name('planned-56'))
    with acting(nurse):
        reject('unknown filters cannot broaden patient scope',lambda:W.queue({'ignore_permissions':1}))
        reject('page zero is invalid',lambda:W.queue({},0))
        reject('another patient task is unavailable',lambda:W.detail(s.name('progress-0')))
        reject('an identity checkbox without current source token is insufficient',lambda:command('assessment_start',dict(name=task,episode=s.base.original('episode-59'),entry_mode='bedside',identity_confirmed=True)))
        token=W.identity(task)['token'];body=dict(name=task,episode=s.base.original('episode-59'),**s.bedside(task));key=str(uuid4());created=command('assessment_start',body,key)
        check('start creates one actual workspace and can replay the original request',command('assessment_start',body,key)==created and W.receipt('assessment_start',key)['found'])
        reject('one receipt cannot be read as another operation',lambda:W.receipt('assessment_cancel',key))
        content=s.contents(59,False);body=dict(data(task),content=content);key=str(uuid4());saved=command('assessment_save',body,key)
        d=W.detail(task);check('missing score persists without becoming zero',d['content']['answers'][1]['state']=='Answered' and d['content']['answers'][1]['score'] is None and not d['task']['responses'][1]['answered'])
        check('real zero remains scored and cannot be confused with missing',d['content']['answers'][0]['score']==0 and d['task']['responses'][0]['answered'])
        check('unable reason persists independently of score',d['content']['answers'][2]['state']=='Unable' and bool(d['content']['answers'][2]['reason']))
        check('ordinary save does not invalidate the patient identity confirmation',W.identity(task)['token']==token)
        check('a lost save response has an original recoverable receipt',W.receipt('assessment_save',key)['result']['recovered'])
        reject('a stale wrapper version cannot overwrite a draft',lambda:command('assessment_save',dict(body,expected_modified='old')))
        p=W.preview('entry',dict(name=task,content=content));check('partial drafts have no invented completed total',not p['ready'] and not p['score']['complete'] and p['score']['total'] is None)
        reject('partial drafts cannot be submitted',lambda:command('assessment_submit',dict(data(task),content=content,token=p['token'])))
        complete=s.contents(59,True);future=dict(complete,observed_at=str(now_datetime()+timedelta(hours=1)));check('future clinical observations fail the review',not W.preview('entry',dict(name=task,content=future))['ready'])
        frappe.get_roles(nurse);frappe.db.savepoint('assessment_live_role');frappe.db.delete('Has Role',dict(parent=nurse,parenttype='User',role='Rehab Nurse'))
        reject('cached roles cannot retain withdrawn source entry permission',lambda:W.detail(task));frappe.db.rollback(save_point='assessment_live_role')
        frappe.db.savepoint('assessment_disabled');frappe.db.set_value('User',nurse,'enabled',0,update_modified=False)
        reject('disabled staff cannot keep an open assessment session',lambda:W.identity(task));frappe.db.rollback(save_point='assessment_disabled')
        frappe.db.savepoint('assessment_bed_source');identity=W.identity(task);old=identity['token'];bed=identity['admission']['bed']
        with acting('Administrator'):
            ip=frappe.get_doc('Inpatient Record',s.base.original('admission-59'));ip.transfer(None,str(now_datetime()),leave_from=bed)
        reject('changed current bed invalidates old bedside confirmation',lambda:command('assessment_save',dict(data(task),bedside_token=old,content=content)));frappe.db.rollback(save_point='assessment_bed_source')
        body=dict(data(task),content=complete);command('assessment_save',body);d=W.detail(task);p=W.preview('entry',dict(name=task,content=complete));check('complete frozen-rule answers pass server review',p['ready'])
        submit=dict(data(task),content=complete,token=p['token']);key=str(uuid4());result=command('assessment_submit',submit,key)
        check('submission freezes content into a real pending-signature record',result['result']['status']=='Pending Signature' and A._read_task(task).docstatus==1)
        check('closed-task submit receipt remains recoverable',W.receipt('assessment_submit',key)['found'])
        check('closed-task replay remains idempotent',command('assessment_submit',submit,key)==result)
        reject('frozen assessment refuses further entry',lambda:command('assessment_save',body))
        reject('frozen assessment cannot acquire a new identity-edit token',lambda:W.identity(task))
    name=s.name('planned-58');owner=s.base.state['users']['nurse-58']
    with acting(owner):command('assessment_start',dict(name=name,episode=s.base.original('episode-58'),**s.bedside(name)))
    with acting(manager):
        d=W.detail(name);command('assessment_delegate',dict(name=name,expected_modified=d['workspace_record']['modified'],responsibilities=[dict(idx=1,user=lead,role='Rehab Nurse')]))
    with acting(lead):
        d=W.detail(name);check('delegated item is visible in the actual queue',any(r['name']==name for r in W.queue(dict(patient=s.base.original('patient-58'),view='pending'))['rows']) and d['editable_items']==[1] and not d['can_conclude'])
        content={k:v for k,v in d['content'].items() if k in ('answers','observed_at','problem','conclusion','recommendations','review_on','goal','notes')};content['answers']=[{k:r.get(k) for k in ('idx','state','score','reason')} for r in content['answers']];content['answers'][0].update(state='Answered',score=0)
        command('assessment_save',dict(data(name),content=content));check('a collaborator can save only the assigned item with actual authorship',W.detail(name)['content']['answers'][0]['actor']==lead)
        reject('a collaborator cannot write the main clinical conclusion',lambda:command('assessment_save',dict(data(name),content=dict(content,conclusion=NOTE))))
        reject('a collaborator cannot submit the main assessment',lambda:command('assessment_submit',dict(data(name),content=content,token='invalid')))
    with acting(manager):
        name=s.name('progress-57');d=W.detail(name);before=json.dumps(d['content'],sort_keys=True);body=dict(name=name,expected_modified=d['workspace_record']['modified'],native_modified=d['task']['modified'],reason=NOTE+' 回滚取消核对');key=str(uuid4());result=command('assessment_cancel',body,key)
        check('cancellation preserves original partial content and operation history',C.wrapper(A._read_task(name)).status=='Cancelled' and json.dumps(W.detail(name)['content'],sort_keys=True)==before and bool(W.events(name)['versions']))
        check('cancel remains recoverable and explicitly is not a refund',W.receipt('assessment_cancel',key)['found'] and '不表示' in result['result']['message'])
        check('entry never creates fees, treatment execution or verified CA',fees==frappe.db.count('Rehab Billing Workspace',{'kind':'Fee'}) and executions==frappe.db.count('Rehab Treatment Execution') and not frappe.db.get_value(A.TASK,s.name('signing-59'),'signature_verified'))
    with acting('Guest'):reject('guest cannot read assessment identities',lambda:W.options())
    return dict(passed=True,count=len(checks),checks=checks,rollback_only=True,new_fees=False,new_treatment_executions=False,hospital_ca=False)


if __name__=='__main__':
    frappe.init('test_rehab_adminv11_20261106');assert frappe.conf.db_name=='test_rehab_adminv11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails;frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(run(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
