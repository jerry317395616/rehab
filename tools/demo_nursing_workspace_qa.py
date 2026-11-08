"""Nursing business and current-authorization regressions; isolated rollback only."""
import json,sys
from uuid import uuid4
from datetime import timedelta
import frappe
from frappe.utils import now_datetime,get_datetime
from demo_nursing_workspace_seed import Seed,DAY,COMPANY,DEPARTMENT,NOTE
from demo_personal_workspace_seed import acting


def run():
    from rehab import nursing_workspace_api as W,nursing_api as N,treatment_v9_store as S,treatment_v9_nursing as V,care_api as C
    seed=Seed();checks=[];manager=seed.state['users']['manager'];nurse=seed.state['users']['nurse-0'];other=seed.state['users']['nurse-1'];reviewer=seed.state['users']['reviewer']
    task=seed.name('nursing-verify-0');parent=seed.name('treatment-unassigned-0');scope=dict(company=COMPANY,department=DEPARTMENT,starts_on=DAY,ends_on=DAY,scope='visible')
    def check(label,value):
        assert value,label;checks.append(label);print('PASS '+label,file=sys.stderr,flush=True)
    def reject(label,fn):
        try:fn()
        except (frappe.PermissionError,frappe.ValidationError,frappe.TimestampMismatchError,frappe.AuthenticationError):frappe.clear_messages()
        else:raise AssertionError(label)
        checks.append(label);print('PASS '+label,file=sys.stderr,flush=True)
    def command(action,data,key=None):return W.command(action,key or str(uuid4()),data)
    with acting(manager):
        reject('query refuses an overlong date range',lambda:W.queue(dict(scope,ends_on='2026-12-31')))
        reject('query refuses hidden or injected filters',lambda:W.queue(dict(scope,ignore_permissions=1)))
        reject('query refuses invalid page zero',lambda:W.queue(scope,0))
        reject('query refuses a foreign institution',lambda:W.queue(dict(scope,company='【演示】V11系统管理演示机构')))
        check('at least fifty unassigned native appointments are actually selectable',W.appointments(COMPANY,DEPARTMENT)['total']>=60)
        before=frappe.get_doc('Rehab Treatment Task',parent);body=dict(treatment_task=parent,parent_modified=str(before.modified),assigned_to=seed.state['users']['lead'],requires_execution=0);key=str(uuid4())
        candidate=seed.state['users']['lead'];frappe.get_roles(candidate);frappe.db.savepoint('nursing_candidate_revoke');frappe.db.delete('Has Role',dict(parent=candidate,parenttype='User',role='Rehab Nurse'))
        reject('fresh candidate role withdrawal prevents assignment despite cached nurse roles',lambda:command('nursing_assign',body))
        frappe.db.rollback(save_point='nursing_candidate_revoke')
        created=command('nursing_assign',body,key);name=created['result']['name']
        check('assignment creates a native responsibility without changing the appointment',frappe.db.get_value(N.TASK,name,'status')=='Assigned' and str(frappe.db.get_value('Rehab Treatment Task',parent,'modified'))==str(before.modified))
        check('assignment request is idempotent and has an original recoverable receipt',command('nursing_assign',body,key)==created and W.receipt('nursing_assign',key)['found'])
        reject('a request ID cannot be reused with different contents',lambda:command('nursing_assign',dict(body,requires_execution=1),key))
        reject('one receipt cannot be recovered as another operation',lambda:W.receipt('nursing_close',key))
        reject('one appointment cannot acquire two active nursing tasks',lambda:command('nursing_assign',dict(body,assigned_to=seed.state['users']['relief'])))
        doc=frappe.get_doc(N.TASK,name)
        replacement=command('nursing_replace',dict(body,nursing_task=name,expected_modified=str(doc.modified),assigned_to=seed.state['users']['relief'],reason=NOTE+' 回滚改派核验'))['result']['name']
        check('reassignment cancels and retains the former task and creates the new responsibility',frappe.db.get_value(N.TASK,name,'status')=='Cancelled' and frappe.db.get_value(N.TASK,replacement,'assigned_to')==seed.state['users']['relief'])
        reject('an outdated nursing version cannot close a task',lambda:command('nursing_close',dict(task=replacement,expected_modified='old',mode='cancel',reason=NOTE)))
        reject('an existing clinical draft prevents direct task cancellation',lambda:command('nursing_close',dict(task=seed.name('nursing-draft-0'),expected_modified=str(frappe.db.get_value(N.TASK,seed.name('nursing-draft-0'),'modified')),mode='cancel',reason=NOTE)))
    with acting(nurse):
        check('nurse sees actual own tasks only',all(r['assigned_to']==nurse for r in W.queue(dict(scope,scope='mine'))['rows']))
        reject('nurse cannot read another patient responsibility',lambda:W.detail(seed.name('nursing-verify-1')))
        reject('nurse cannot dispatch responsibilities',lambda:W.appointments(COMPANY,DEPARTMENT))
        detail=W.detail(task);check('detail has the original encounter and episode',detail['encounter_key']=='ip:'+seed.original('admission-0') and bool(detail['episode']))
        check('collaborative nursing assessment retains its actual source',any(r['name']==seed.name('assessment-0') for r in detail['assessments']))
        body=dict(nursing_task=task,expected_modified=str(frappe.db.get_value(N.TASK,task,'modified')),identity_checked=1,project_checked=0,frequency_checked=1,note='')
        reject('a mismatch requires an actual reason',lambda:command('nursing_check',body))
        value=command('nursing_observation_save',dict(task=task,phase='Before',facts=NOTE,vitals={'temperature':0,'spo2':None}))['result'];name=value['name']
        check('zero measurement is retained and unmeasured values stay absent',value['content']['vitals']=={'temperature':0.0} and value['content']['observed_at']=='')
        reject('future observations are refused',lambda:command('nursing_observation_submit',dict(task=task,phase='Before',facts=NOTE,observed_at=str(now_datetime()+timedelta(minutes=5)),vitals={})))
        reject('submitted observation requires an actual time',lambda:command('nursing_observation_submit',dict(task=task,phase='Before',facts=NOTE,vitals={})))
        reject('stale observation version cannot overwrite a draft',lambda:command('nursing_observation_save',dict(task=task,name=name,expected_modified='old',phase='Before',facts=NOTE,vitals={})))
        body=dict(task=task,name=name,expected_modified=value['modified'],reason=NOTE+' 回滚删除草稿');key=str(uuid4())
        result=command('nursing_observation_delete',body,key)
        check('draft deletion is logical and keeps its auditable history',result['result']['deleted'] and frappe.db.get_value(S.RECORD,name,'status')=='Cancelled' and bool(S.history(S.read(name))))
        check('deleted draft receipt is still recoverable',W.receipt('nursing_observation_delete',key)['found'])
        reject('a submitted observation cannot be deleted',lambda:command('nursing_observation_delete',dict(task=seed.name('nursing-completed-0'),name=seed.name('observation-After-0'),expected_modified=str(frappe.db.get_value(S.RECORD,seed.name('observation-After-0'),'modified')),reason=NOTE)))
        doc=frappe.get_doc(N.TASK,seed.name('nursing-cancelled-0'))
        reject('closed tasks refuse observations occurring after closure',lambda:command('nursing_observation_submit',dict(task=doc.name,phase='Before',facts=NOTE,observed_at=str(now_datetime()),vitals={},late_reason=NOTE)))
        reject('closed task late entries require original evidence',lambda:command('nursing_observation_submit',dict(task=doc.name,phase='Before',facts=NOTE,observed_at=str(doc.closed_at),vitals={})))
        value=command('nursing_observation_submit',dict(task=doc.name,phase='Before',facts=NOTE,observed_at=str(doc.closed_at),vitals={},late_reason=NOTE+' 原软件事件依据'))['result']
        check('evidenced observation preceding closure is retained as a late entry',value['status']=='Completed')
        draft=C.read_record(seed.name('record-draft-0'));body=dict(task=draft.nursing_task,name=draft.name,expected_modified=str(draft.modified),answers={'f001':0,'f002':0,'f003':NOTE},actual_start=None,actual_end=None,outcome='',adverse_event=None,adverse_notes='')
        saved=command('nursing_record_save',body)['result'];check('actual nursing draft save retains explicit zeros',saved['answers']['f001']==0 and float(saved['answers']['f002'])==0)
        reject('nursing draft save refuses an outdated source version',lambda:command('nursing_record_save',body))
        doc=frappe.get_doc(C.RECORD,draft.name);cancelled=command('nursing_record_cancel',dict(task=doc.nursing_task,name=doc.name,expected_modified=str(doc.modified),reason=NOTE+' 回滚草稿取消'))
        check('unsubmitted nursing record can be cancelled with original history retained',cancelled['result']['record']['status']=='Cancelled' and frappe.db.exists(C.RECORD,doc.name))
        finished=C.read_record(seed.name('record-completed-0'))
        reject('archived nursing care cannot be cancelled',lambda:command('nursing_record_cancel',dict(task=finished.nursing_task,name=finished.name,expected_modified=str(finished.modified),reason=NOTE)))
        hand=seed.name('handover-Pending-0');doc=S.read(hand)
        reject('author cannot accept on behalf of the named recipient',lambda:command('nursing_handover_accept',dict(name=hand,task=doc.source_name,expected_modified=str(doc.modified),note=NOTE,acknowledged=1)))
    with acting(reviewer):
        reject('handoff recipient retains no general nursing task read permission',lambda:N.read_task(seed.name('nursing-completed-0')))
        reject('handoff receipt does not grant general order read permission',lambda:frappe.get_doc('Rehab Order',seed.name('order-0')).check_permission('read'))
        detail=W.detail(seed.name('nursing-completed-0'));check('named recipient reads only the limited handoff projection',not detail['can_observe'] and not detail['observations'] and not detail['events'] and not detail['assessments'])
        doc=S.read(hand);body=dict(name=hand,task=doc.source_name,expected_modified=str(doc.modified),note=NOTE,acknowledged=0)
        reject('handoff acceptance requires explicit actual confirmation',lambda:command('nursing_handover_accept',body))
        accepted=command('nursing_handover_accept',dict(body,acknowledged=1));check('named recipient actually accepts their bound handoff',accepted['result']['status']=='Accepted')
        doc=S.read(hand);reviewed=command('nursing_handover_review',dict(body,expected_modified=str(doc.modified),acknowledged=1));check('actual professional recipient records their own processing',reviewed['result']['status']=='Reviewed')
    with acting(nurse):
        doc=S.read(hand);done=command('nursing_handover_recheck',dict(name=hand,task=doc.source_name,expected_modified=str(doc.modified),note=NOTE,acknowledged=1));check('original nurse actually completes the final recheck',done['result']['status']=='Rechecked')
        frappe.get_roles(nurse);frappe.db.savepoint('nursing_revoke');frappe.db.delete('Has Role',dict(parent=nurse,parenttype='User',role='Rehab Nurse'))
        reject('fresh nurse role withdrawal blocks writes despite a primed role cache',lambda:command('nursing_observation_save',dict(task=task,phase='Before',facts=NOTE,vitals={})))
        reject('fresh nurse role withdrawal also blocks recovering write receipts',lambda:W.receipt('nursing_observation_delete',key))
        frappe.db.rollback(save_point='nursing_revoke')
    with acting(other):reject('an unrelated nurse cannot read another handoff',lambda:S.read(hand))
    with acting('Guest'):reject('guest cannot enter the nursing workspace',W.options)
    return dict(passed=True,site=frappe.local.site,count=len(checks),checks=checks,rollback_only=True,new_treatment_executions=False,new_fees=False)


if __name__=='__main__':
    frappe.init('test_rehab_adminv11_20261106');assert frappe.conf.db_name=='test_rehab_adminv11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails;frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(run(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
