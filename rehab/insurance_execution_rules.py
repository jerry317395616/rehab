"""Reconcile physical execution evidence without creating a billable service.

Only the internal collector seals these projections after checking the private
source. No endpoint accepts a projection or a clinical-intent override.
"""
from decimal import Decimal
import re
from rehab.execution_rules import RUN,SCHEMA
from rehab.execution_history_rules import run_period,instant,match_native
from rehab.onsite_rules import digest

SOURCE_SCHEMA='rehab-finance-execution-source-v1'
TASK_KEYS=('name','patient','company','rehab_order','therapy_type','department','assigned_to','starts_at','ends_at','accepted_at','room','equipment','equipment_asset','execution_schema')
SOURCE_KEYS={'schema','name','treatment_task','patient','company','rehab_order','actor','status','actual_start','actual_end','task_digest','source_digest'}


def task_digest(task):
    return digest({k:str(task[k]) if task.get(k) is not None else None for k in TASK_KEYS})


def seal_source(task,run,as_of):
    period=run_period(task,run,as_of)
    result={k:run.get(k) for k in ('name','treatment_task','patient','company','rehab_order','actor','status')}
    result.update(schema=SOURCE_SCHEMA,actual_start=str(period['actual_start']),actual_end=str(period['actual_end']) if period['actual_end'] else None,
        task_digest=task_digest(task),source_digest=digest({k:str(v) if v is not None else None for k,v in run.items()}))
    return result


def reconcile(history,records,current_intent=None):
    """Corroborate one native service, or retain an unresolved physical fact.

    A private, exact current clinical intent can participate in its own policy
    check. It never converts that intent into a submitted historical service.
    """
    if 'executions' not in records:return history
    from rehab.insurance_history_rules import index,num
    sources=index(records['executions']);tasks=index(records['tasks']);sessions=index(records['sessions'])
    clock=instant(history['as_of']);seen=set();rows=[];issues=[]
    # Idempotent when the private clinical projector adds the current intent.
    history['issues']=[i for i in history['issues'] if i['source_type']!=RUN]
    def issue(code,name,message):issues.append(dict(code=code,source_type=RUN,source_name=name,message=message))
    for r in sources.values():
        t=tasks.get(r.get('treatment_task'))
        if (set(r)!=SOURCE_KEYS or r.get('schema')!=SOURCE_SCHEMA or not t or
            r.get('patient') not in history.get('patient_members',[history['patient']]) or r.get('company')!=history['company'] or
            any(r.get(k)!=t.get(k) for k in ('patient','company','rehab_order')) or r.get('actor')!=t.get('assigned_to') or
            r.get('task_digest')!=task_digest(t) or not re.fullmatch('[0-9a-f]{64}',str(r.get('source_digest') or '')) or
            t.get('status') not in ('Accepted','Completed','Not Completed')):
            raise ValueError('实际执行的患者、机构、原任务或已核对来源不一致，不能按完整历史放行。')
        if t['name'] in seen:raise ValueError('同一治疗任务存在重复实际执行来源，不能静默消重。')
        seen.add(t['name']);start=instant(r['actual_start']);end=instant(r['actual_end']) if r['actual_end'] else None
        if (r['status'] not in ('Running','Ended','Interrupted') or start>clock or
            (r['status']=='Running' and end is not None) or
            (r['status']!='Running' and (end is None or not start<end<=clock)) or
            (t['status']=='Completed' and r['status']!='Ended')):raise ValueError('实际执行状态或实际起止不完整，不能推测已经结束或补计完整次数。')
        period=dict(start=start,actual_end=end,open=r['status']=='Running',interrupted=r['status']=='Interrupted')
        matches=[s for s in history['services'] if s.get('task')==t['name'] and s.get('source_type')=='Therapy Session']
        native=None;intent=None
        if len(matches)==1:
            native=sessions.get(matches[0]['source_name'])
            try:
                if not native or str(native.get('docstatus'))!='1':raise ValueError()
                match_native(period,native)
            except ValueError:
                native=None;issue('execution_native_mismatch',r['name'],'实际执行与原生已提交治疗时段或结束状态不一致，须核对原始来源。')
        elif len(matches)>1:issue('execution_duplicate_native',r['name'],'一次实际执行关联了多份已提交治疗，不能选择一份作为完整依据。')
        elif current_intent:
            proposed=[s for s in history['services'] if s.get('task')==t['name'] and s.get('id')==current_intent and s.get('source_type')=='Rehab Clinical Record']
            if len(proposed)==1 and r['status']=='Ended' and (instant(proposed[0]['starts_at']),instant(proposed[0]['ends_at']))==(start,end):intent=proposed[0]['source_name']
        if not native and not intent:
            code='execution_running' if r['status']=='Running' else 'execution_interrupted' if r['status']=='Interrupted' else 'execution_pending_native'
            issue(code,r['name'],'保留已开始的实际执行事实；尚未形成一致的正式治疗依据，不能按零历史或完整可计费服务放行。')
        delta=end-start if end else None
        rows.append(dict(name=r['name'],patient=r['patient'],treatment_task=t['name'],status=r['status'],actual_start=str(start),actual_end=str(end) if end else None,
            minutes=num(Decimal(delta.days*86400000000+delta.seconds*1000000+delta.microseconds)/60000000) if delta else None,
            native_session=native['name'] if native else None,clinical_intent=intent,reconciled=bool(native or intent),billable_service_created=False))
        if native:matches[0]['execution_source']=r['name']
    for t in tasks.values():
        if t.get('execution_schema')==SCHEMA and t['name'] not in seen and any(s.get('task')==t['name'] for s in history['services']):
            issue('missing_execution_source',t['name'],'已采用现场执行流程的任务缺少实际执行来源，不能仅凭临床记录宣告历史完整。')
    history['plans']=[p for p in history['plans'] if p['source_name'] not in seen]
    history['execution_records']=rows;history['issues']+=issues;history['source_complete']=not history['issues']
    history['counts'].update(actual_executions=len(rows),unreconciled_executions=sum(not r['reconciled'] for r in rows),actual_services=len(history['services']),active_plans=len(history['plans']),issues=len(history['issues']))
    if history['issues']:history['financial_totals']=None
    return history
