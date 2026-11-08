"""Departmental permission, cutoff, source and report regressions; rollback only."""
import json,secrets,sys
from uuid import uuid4
import frappe
from frappe.utils import now_datetime,add_days
from demo_department_workspace_seed import Seed,DAY,COMPANY,DEPARTMENT,READER,BOARD
from demo_personal_workspace_seed import acting


def run():
    from rehab import department_workspace_api as W,workbench_v15_department as D,workbench_v15_api as V,workbench_v15_store as S
    from rehab import operations_v13_metrics as M,assessment_api as A,workbench_v15_tasks as T
    seed=Seed();manager=seed.state['users']['manager'];checks=[];scope=dict(company=COMPANY,department=DEPARTMENT,day=DAY,period='day')
    def check(label,value):
        assert value,label;checks.append(label);print('PASS '+label,file=sys.stderr,flush=True)
    def reject(label,fn):
        try:fn()
        except (frappe.PermissionError,frappe.ValidationError,frappe.TimestampMismatchError):frappe.clear_messages()
        else:raise AssertionError(label)
        checks.append(label);print('PASS '+label,file=sys.stderr,flush=True)
    with acting(manager):
        value=W.overview(**scope);cutoff=value['cutoff']
        check('current operating lists each contain at least fifty actual cases',all(len(value[key])>=50 for key in ('patients','assessments','treatments','overdue','reviews','issues','ranking')))
        check('seven day trend is source derived and retains the partial current day',len(value['trend'])==7 and value['trend'][-1]['date']==DAY and value['trend'][-1]['partial'])
        check('scheduled appointments are never counted as completed treatment',value['totals']['treatments']>=60 and value['totals']['treatment_finished']==0)
        check('native missing deadlines are not invented for pending review',all(not row['due'] for row in value['reviews']))
        check('inpatient and outpatient patient rows are distinct by patient identity',len(value['patients'])==len({row['patient'] for row in value['patients']}))
        patient_index={row['patient']:row for row in value['patients']}
        check('latest outpatient visit is not replaced by an older active episode',all(patient_index[src['patient']]['encounter']==src['encounter'] for src in seed.state['sources'].values()))
        original=M.workload(COMPANY,DEPARTMENT,dict(start=DAY,end=DAY,cutoff=cutoff))
        exact={r['name']:(r['performance'],r['assessments'],r['nursing']) for r in original['summaries']}
        check('workload ranks use the original metric module and actual submitters',all(exact[r['name']]==(r['performance'],r['assessments'],r['nursing']) for r in value['ranking']))
        check('both physician and therapist rankings contain sixty actual submitters',sum('康复医师' in r['roles'] for r in value['ranking'])>=60 and sum('治疗师' in r['roles'] for r in value['ranking'])>=60)
        selected=seed.state['users']['physician-0']
        facts=W.facts(**scope,cutoff=cutoff,actor=selected,metric='assessments',ranking_snapshot=value['ranking_snapshot'])
        check('rank drilldown returns the actual submitted record',len(facts['rows'])==1 and facts['rows'][0]['task']==seed.name('assessment-physician-completed-0') and facts['rows'][0]['fact_actor']==selected)
        reject('changed ranking digest cannot return an unrelated set of facts',lambda:W.facts(**scope,cutoff=cutoff,ranking_snapshot='stale',metric='assessments'))
        reject('future observation dates are rejected',lambda:W.overview(**dict(scope,day=add_days(now_datetime().date(),1))))
        reject('invalid ranking periods are rejected',lambda:W.overview(**dict(scope,period='year')))
        reject('foreign institution is outside the current reporting scope',lambda:W.overview(**dict(scope,company='【演示】V11系统管理演练机构')))
        detail=W.detail('assessment',seed.name('assessment-in-progress-0'))
        check('source detail retains patient encounter and rehabilitation episode',bool(detail['encounter'] and detail['episode']))
        reject('outdated source versions cannot enter a task detail',lambda:W.detail('assessment',detail['name'],'old-version'))
        impact=W.detail('treatment',seed.name('treatment-0'))
        check('impacted schedule retains its native device hold and work order',impact['issue']['work_order']==seed.name('work-order-0') and not frappe.db.exists('Rehab Treatment Execution',dict(treatment_task=impact['name'])))
        from rehab import operations_v13_equipment as E
        native_stopped=E.stopped;reads=[]
        def observed_stopped(resource,lock=True):
            reads.append(lock);return native_stopped(resource,lock=lock)
        E.stopped=observed_stopped
        try:
            source=T.source('treatment',seed.name('treatment-0'));T.device_issue(source)
            check('read-only equipment impact projection never acquires a writer lock',reads==[False])
            reject('a stopped device still prevents treatment preflight',lambda:T.verify(source,source.assigned_to))
            check('treatment preflight retains the original device writer lock',reads[-1] is True)
        finally:E.stopped=native_stopped
        # A source-reader fixture deliberately changes only the current assignee.
        # It is not a production transition and is rolled back immediately.
        point='department_assignee_fixture';frappe.db.savepoint(point)
        task=seed.name('assessment-physician-completed-0');other=seed.state['users']['physician-1']
        frappe.db.set_value(A.TASK,task,'assigned_to',other)
        observed=M.workload(COMPANY,DEPARTMENT,dict(start=DAY,end=DAY,cutoff=cutoff))
        check('a later assignee cannot replace the actual submitted-by attribution',next(r for r in observed['summaries'] if r['name']==selected)['assessments']==1)
        reject('source modification invalidates the old operating snapshot',lambda:W.overview(**scope,cutoff=cutoff,snapshot=value['snapshot']))
        frappe.db.rollback(save_point=point)
        native=D.overview(COMPANY,DEPARTMENT,DAY,cutoff)
        check('full and lightweight projections have the same canonical source snapshot',native['snapshot']==value['snapshot'])
        check('unavailable older linked contexts retain readable tasks without clinical actions',
              bool([r for r in native['overdue'] if r.get('context_unavailable')]) and
              all(not r['encounter'] and not r['episode'] and not r['can_start'] and not r['can_transfer']
                  for r in native['overdue'] if r.get('context_unavailable')))
        key=str(uuid4());body=dict(company=COMPANY,department=DEPARTMENT,day=DAY,cutoff=cutoff,snapshot=value['snapshot'])
        report=W.command('report',key,body)
        check('report creation stores the exact original scope and statistics',report['result']['report']['totals']==value['totals'] and report['result']['report']['definition']=='V15-科室运行-2')
        check('report request is idempotent and recoverable',W.command('report',key,body)==report and W.receipt('report',key)['result']['report']['name']==report['result']['report']['name'])
        reject('one report nonce cannot substitute a different scope',lambda:W.command('report',key,dict(body,day=add_days(DAY,-1))))
        V.download(report['result']['report']['name']);download=frappe.response.filecontent.decode('utf-8-sig')
        check('CSV download contains the retained reporting rule and source totals','V15-科室运行-2' in download and 'assessment_finished' in download and '完成事实截止' in download)
        # A new real submission is made after the fixed cutoff, then rolled back.
        point='department_after_cutoff';frappe.db.savepoint(point)
        doc=A._read_task(seed.name('assessment-assigned-0'))
    with acting(selected):
        A.submit_assessment(doc.name,[dict(idx=1,answered=True,score=0)],'【演示】截止后软件提交回滚验证','【演示】',expected_modified=str(doc.modified),assessed_at=str(now_datetime()))
    with acting(manager):
        after=M.workload(COMPANY,DEPARTMENT,dict(start=DAY,end=DAY,cutoff=cutoff))
        check('real completion after the selected cutoff is excluded',next(r for r in after['summaries'] if r['name']==selected)['assessments']==1)
        frappe.db.rollback(save_point=point)
        frappe.get_roles(manager);frappe.db.savepoint('department_role')
        frappe.db.delete('Has Role',dict(parent=manager,parenttype='User',role='Rehab Manager'))
        reject('fresh department role withdrawal blocks snapshot access',lambda:W.overview(**scope))
        reject('fresh department role withdrawal also blocks report recovery',lambda:W.receipt('report',key))
        frappe.db.rollback(save_point='department_role')
    # Composite user may work on authorized clinical sources personally, but
    # has only the Summary role for the department entry.
    with acting('Administrator'):
        user='rehab.demo.department.summary.rollback.'+uuid4().hex+'@example.invalid';old=frappe.flags.in_import
        try:
            frappe.flags.in_import=True
            frappe.get_doc(dict(doctype='User',email=user,first_name='【演示】汇总权限回滚',enabled=1,user_type='System User',send_welcome_email=0,new_password=secrets.token_urlsafe(32),
                roles=[dict(role=r) for r in (READER,BOARD,'Rehab Physician','Rehab Workbench Summary')])).insert()
        finally:frappe.flags.in_import=old
        for row in frappe.get_all('User Permission',filters={'user':manager},fields=['allow','for_value','apply_to_all_doctypes']):
            frappe.get_doc(dict(doctype='User Permission',user=user,**row)).insert()
    with acting(user):
        overview=W.overview(**scope)
        check('summary-only department entry never returns patient task or staff details',not overview['can_detail'] and all(not overview[key] for key in ('patients','assessments','treatments','overdue','reviews','issues','workload','ranking')))
        reject('summary-only role cannot retrieve a source detail',lambda:W.detail('assessment',seed.name('assessment-in-progress-0')))
        reject('summary-only role cannot retrieve actual completion facts',lambda:W.facts(**scope,cutoff=cutoff,ranking_snapshot=value['ranking_snapshot']))
        check('another actor does not receive a manager report receipt',not W.receipt('report',key)['found'])
    with acting('Guest'):reject('guest cannot read department data',lambda:W.overview(**scope))
    return dict(passed=True,site=frappe.local.site,count=len(checks),checks=checks,rollback_only=True,new_treatment_executions=False,outbound_messages=False)


if __name__=='__main__':
    frappe.init('test_rehab_adminv11_20261106');assert frappe.conf.db_name=='test_rehab_adminv11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails;frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(run(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
