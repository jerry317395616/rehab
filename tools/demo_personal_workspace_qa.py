"""Rollback-only native permission, provenance and handoff regression checks."""
import json
from uuid import uuid4
import frappe
from demo_personal_workspace_seed import Seed,COMPANY,DEPARTMENT,NOTE,acting


def run():
    from rehab import assessment_api as A,workbench_workspace_api as W,workbench_v15_api as V,workbench_v15_store as S
    from rehab import workbench_v15_tasks as T
    seed=Seed();users=seed.state['users'];checks=[];scope=dict(role='Rehab Physician',day=seed.day,company=COMPANY,department=DEPARTMENT)
    def check(label,condition):assert condition,label;checks.append(label)
    def reject(label,fn):
        try:fn()
        except (frappe.PermissionError,frappe.ValidationError,frappe.TimestampMismatchError):frappe.clear_messages()
        else:raise AssertionError(label)
        checks.append(label)
    with acting(users['doctor']):
        reject('personal workbench cannot query another institution',lambda:W.queue(**dict(scope,company='【演示】V11系统管理演练机构')))
        first=W.queue(**scope);second=W.queue(page=2,**scope)
        check('actual native responsibility rows have at least fifty cases and distinct paging',first['total']>=120 and not {r['name'] for r in first['rows']}&{r['name'] for r in second['rows']})
        chosen=W.queue(values=dict(status='In Progress'),**scope)
        check('status filtering uses real in-progress task state',chosen['total']==60)
        task=V.task('assessment',seed.name('task-pending-0'))
        check('actual assigned task remains linked to the patient visit and rehabilitation episode',bool(task['episode'] and task['encounter'] and task['can_start']))
        check('entering a task rechecks actual responsibility',V.verify('assessment',task['name'],task['version'])['name']==task['name'])
        reject('stale task versions cannot open an outdated action',lambda:V.verify('assessment',task['name'],'stale-version'))
        metric=W.queue(view='efficiency',**scope)
        check('personal completed work uses the actual operations-module metric source',metric['total']==60 and metric['personal']['assessments']==60 and metric['rule']=='V13-绩效归属-1')
        old=V.layout_name('Rehab Physician');doc=S.find(old,'layout');version=str(doc.modified) if doc else ''
        settings=dict(cards=['tasks','unfinished','workload','patients'],hidden=['patients'],company=COMPANY,department=DEPARTMENT,window='today',order='created')
        key=str(uuid4());body=dict(role='Rehab Physician',settings=settings,version=version)
        result=W.command('layout',key,body);same=W.command('layout',key,body)
        check('layout saves real per-account state and the original request is idempotent',result==same and result['result']['layout']==settings)
        reject('one layout request cannot substitute a different body',lambda:W.command('layout',key,dict(body,settings=dict(settings,order='due'))))
        check('layout preferences are actually returned to a fresh page',W.options()['layouts']['Rehab Physician']==settings)
        reject('mandatory responsibility panels cannot be hidden',lambda:W.command('layout',str(uuid4()),dict(body,version=result['result']['layout_version'],settings=dict(settings,hidden=['tasks']))))
        message=seed.name('message-0');read=W.command('read',str(uuid4()),dict(ids=[message],confirmed=True))
        check('acknowledging a notification persists a real reading time',bool(read['result']['message']['read_at']))
    with acting(users['manager']):
        bound=seed.state['sources']['0'];entry=bound['encounter']
        binding=dict(inpatient_record=entry[3:]) if entry.startswith('ip:') else dict(patient_encounter=entry[3:])
        extra=A.assign_assessments(bound['patient'],COMPANY,'Inpatient' if entry.startswith('ip:') else 'Outpatient',DEPARTMENT,
            'Initial',seed.day,[dict(template=seed.name('template-completed-0'),assignee=users['doctor'],role='Rehab Physician')],
            remarks=NOTE,request_id=str(uuid4()),**binding)['tasks'][0]['name']
    with acting(users['doctor']):
        task=V.task('assessment',extra);key=str(uuid4());body=dict(name=extra,version=task['version'],receiver=users['receiver'],reason=NOTE,notify=False,confirmed=True)
        handoff=W.command('transfer',key,body);same=W.command('transfer',key,body)
        check('handoff request is persisted only once',handoff==same)
        transfer=handoff['result']['transfer'];check('sender retains responsibility until explicit receiving',A._read_task(extra).assigned_to==users['doctor'] and transfer['state']=='Pending')
        reject('sender cannot accept a task on behalf of the proposed receiver',lambda:W.command('receive',str(uuid4()),dict(name=transfer['name'],version=task['version'],confirmed=True)))
    with acting(users['receiver']):
        reject('receiver cannot edit another clinician task before accepting it',lambda:A.save_assessment(extra,[dict(idx=1,answered=False,score=None)],expected_modified=task['version']))
        accepted=W.command('receive',str(uuid4()),dict(name=transfer['name'],version=task['version'],confirmed=True))
        check('explicit acceptance transfers actual ownership and preserves original clinical progress',accepted['result']['transfer']['state']=='Accepted' and A._read_task(extra).assigned_to==users['receiver'] and A._read_task(extra).status=='Assigned')
    with acting(users['doctor']):
        reject('former assignee cannot continue after the accepted handoff',lambda:V.verify('assessment',extra,str(frappe.db.get_value(A.TASK,extra,'modified'))))
    with acting(users['reviewer']):
        value=W.queue(role='Rehab Clinical Reviewer',day=seed.day,company=COMPANY,department=DEPARTMENT)
        check('clinical reviewer receives actual assigned pending-review orders',value['total']==60 and all(r['kind']=='review' and r['status']=='Pending Review' for r in value['rows']))
        row=value['rows'][0];verified=V.verify('review',row['name'],row['version'])
        check('review handoff points to the actual order review interface',verified['route']=='/03/04' and not verified['due'])
        from rehab import workflow
        outcome=workflow.review_order(row['name'],'accept',NOTE)
        check('actual clinical acceptance retains the unconnected signature gate',outcome['status']=='Awaiting Signature' and not frappe.db.get_value('Rehab Order',row['name'],'signature_verified'))
    with acting(users['manager']):
        doc=A._read_task(seed.name('task-transfer-1'));frappe.get_roles(users['receiver'])
        point='role_withdrawal';frappe.db.savepoint(point)
        frappe.db.delete('Has Role',dict(parent=users['receiver'],parenttype='User',role='Rehab Physician'))
        reject('withdrawn receiver role takes effect even with an already-loaded role cache',lambda:T.eligible(doc,users['receiver']))
        frappe.db.rollback(save_point=point)
    with acting('Guest'):reject('guest cannot read personal responsibility data',lambda:W.queue(**scope))
    return dict(passed=True,count=len(checks),checks=checks,site=frappe.local.site,scratch_changes_rolled_back=True,outbound_messages=False)


if __name__=='__main__':
    frappe.init('test_rehab_adminv11_20261106');assert frappe.conf.db_name=='test_rehab_adminv11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails;frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(run(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
