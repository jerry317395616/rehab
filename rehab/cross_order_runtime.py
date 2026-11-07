"""Shared patient/group reservation ledger; identifiers never enter CP-SAT."""
from datetime import datetime,timedelta,date
import frappe
from frappe.utils import get_datetime
from rehab.cross_order_rules import MAX_HISTORY,validate
from rehab.cross_order_policies import current_segments
from rehab.prescription_rules import FrequencyViolation

TASK='Rehab Treatment Task'
from rehab.execution_history import TASK_FIELDS
SESSION_FIELDS='name,rehab_order,patient,company,therapy_type,docstatus,start_date,start_time,duration,rehab_treatment_task'
ACTIVE={'Scheduled','Accepted','Completed'}


def fail():frappe.throw('跨医嘱项目组的排程与实际记录不完整或关联不一致，须先核对；不会按零历史放行。')


def _actual(row):
    from rehab.execution_history import checked,native_interval
    return checked(native_interval,row)


class Ledger:
    def __init__(self,patient,company,projects,start,end,lock=False):
        self.patient=patient;self.company=company;self.projects=set(projects);self.tasks={};self.sessions={};self.periods={}
        from rehab.patient_history_scope import capture
        self.identity_scope=capture(patient);self.patients=set(self.identity_scope['patients'])
        suffix=' for update nowait' if lock else '';marks=','.join(['%s']*len(projects));args=[tuple(sorted(self.patients)),company,*projects,end,start]
        tasks=frappe.db.sql('select '+TASK_FIELDS+' from `tabRehab Treatment Task` where patient in %s and company=%s and therapy_type in ('+marks+") and (starts_at is null or ends_at is null or ends_at<=starts_at or (starts_at<%s and ends_at>%s)) order by name limit "+str(MAX_HISTORY+1)+suffix,args,as_dict=True)
        sessions=frappe.db.sql('select '+SESSION_FIELDS+' from `tabTherapy Session` where patient in %s and company=%s and therapy_type in ('+marks+") and docstatus!=2 and (start_date is null or start_time is null or duration is null or duration<=0 or (timestamp(start_date,start_time)<%s and timestampadd(MICROSECOND,round(duration*60000000),timestamp(start_date,start_time))>%s)) order by name limit "+str(MAX_HISTORY+1)+suffix,args,as_dict=True)
        self.tasks={r.name:r for r in tasks};self.sessions={r.name:r for r in sessions}
        # Actual execution is independently selected by actual time. A long
        # overrun must remain visible even if its planned slot is out of range.
        from rehab import execution_history as history
        from rehab.execution_rules import RUN
        runs=history.select(RUN,history.RUN_FIELDS,"patient in %s and company=%s and (status='Running' or status not in ('Ended','Interrupted') or actual_start is null or actual_end is null or actual_end<=actual_start or actual_start<%s and actual_end>%s)",(tuple(sorted(self.patients)),company,end,start),lock)
        referenced={r.treatment_task for r in runs}
        retained={**self.tasks,**{r.name:r for r in history.task_rows(referenced-set(self.tasks),lock)}}
        relevant=[]
        for run in runs:
            task=retained.get(run.treatment_task)
            if not task or task.patient not in self.patients or task.company!=company:fail()
            if task.therapy_type in self.projects:relevant.append(run)
        all_periods=history.periods(retained,relevant)
        for name,period in all_periods.items():
            task=retained[name]
            if task.patient not in self.patients or task.company!=company:fail()
            if task.therapy_type in self.projects:self.tasks[name]=task;self.periods[name]=period
        # Follow retained links beyond the date filter, then validate their full
        # identity. A missing/mismatched pair must not disappear from counting.
        linked_tasks={r.rehab_treatment_task for r in sessions if r.rehab_treatment_task}-set(self.tasks)
        if linked_tasks:
            rows=frappe.db.sql('select '+TASK_FIELDS+' from `tabRehab Treatment Task` where name in ('+','.join(['%s']*len(linked_tasks))+') order by name limit '+str(MAX_HISTORY+1)+suffix,sorted(linked_tasks),as_dict=True)
            self.tasks.update({r.name:r for r in rows})
            if not linked_tasks.issubset(self.tasks):fail()
        # A selected plan/session can point to an execution outside the
        # requested window. Read and validate that retained association too.
        related=history.by_tasks(self.tasks,lock)
        self.periods.update(history.periods(self.tasks,related))
        names=set(self.tasks);linked_sessions={r.therapy_session for r in self.tasks.values() if r.therapy_session}
        if names or linked_sessions:
            clauses=[];params=[]
            for field,values in (('rehab_treatment_task',names),('name',linked_sessions)):
                if values:clauses.append(field+' in ('+','.join(['%s']*len(values))+')');params.extend(sorted(values))
            rows=frappe.db.sql('select '+SESSION_FIELDS+' from `tabTherapy Session` where docstatus!=2 and ('+' or '.join(clauses)+') order by name limit '+str(MAX_HISTORY+1)+suffix,params,as_dict=True)
            self.sessions.update({r.name:r for r in rows})
        if len(self.tasks)>MAX_HISTORY or len(self.sessions)>MAX_HISTORY:frappe.throw('本次跨医嘱来源范围过大，须缩小期间或核对来源，不能截断数据。')

    def occurrences(self,exclude_tasks=(),exclude_session=None):
        excluded={exclude_tasks} if isinstance(exclude_tasks,str) else set(exclude_tasks or ());by_task={};used=set();result=[]
        for row in self.tasks.values():
            if row.patient not in self.patients or row.company!=self.company or row.therapy_type not in self.projects:fail()
        for session in self.sessions.values():
            if session.patient not in self.patients or session.company!=self.company or session.therapy_type not in self.projects:fail()
            _actual(session)
            if session.rehab_treatment_task:
                task=self.tasks.get(session.rehab_treatment_task)
                from rehab.execution_rules import SCHEMA
                if task and task.get('execution_schema')==SCHEMA and task.name not in self.periods:fail()
                if not task or (task.status not in ('Accepted','Completed') and task.name not in self.periods) or any(session.get(k)!=task.get(k) for k in ('patient','company','therapy_type','rehab_order')):fail()
                a,b=_actual(session)
                if task.name in self.periods:
                    from rehab.execution_history import checked,match_native
                    checked(match_native,self.periods[task.name],session)
                elif not task.starts_at or not task.ends_at or a<get_datetime(task.starts_at) or b>get_datetime(task.ends_at):fail()
                if session.rehab_treatment_task in by_task:fail()
                if task.therapy_session and task.therapy_session!=session.name:fail()
                by_task[task.name]=session
        for task in self.tasks.values():
            if task.status not in ACTIVE and task.name not in self.periods:continue
            session=by_task.get(task.name) or self.sessions.get(task.therapy_session)
            if task.status=='Completed' and (not session or session.docstatus!=1 or task.therapy_session!=session.name):fail()
            if task.therapy_session and not session:fail()
            if session:used.add(session.name)
            if task.name in excluded:continue
            try:start,end=get_datetime(task.starts_at),get_datetime(task.ends_at)
            except (ValueError,TypeError):fail()
            if task.starts_at is None or task.ends_at is None or end<=start:fail()
            if session and session.docstatus==1:start,end=_actual(session)
            period=self.periods.get(task.name)
            if period:start,end=period['start'],period['end']
            result.append(dict(key='task:'+task.name,start=start,end=end,therapy_type=task.therapy_type,
                source=period['source'] if period else 'native-session' if session and session.docstatus==1 else 'reservation',
                open=period['open'] if period else False,interrupted=period['interrupted'] if period else False,
                actual_end=period['actual_end'] if period else end if session and session.docstatus==1 else None))
        for session in self.sessions.values():
            if session.name in used or session.name==exclude_session or session.rehab_treatment_task in excluded:continue
            start,end=_actual(session);result.append(dict(key='session:'+session.name,start=start,end=end,therapy_type=session.therapy_type))
        return result


def _bounds(value,start,end):
    margin=timedelta(days=value['period_days'],minutes=value['gap_minutes']+1440)
    try:return start-margin,end+margin
    except OverflowError:frappe.throw('服务日期超出可核对范围。')


def assert_proposals(patient,company,proposals,exclude_tasks=(),exclude_session=None,lock=False):
    if not proposals:return
    if lock:
        from rehab.patient_history_scope import capture,lock_patients
        lock_patients(capture(patient))
    start=min(r['start'] for r in proposals);end=max(r['end'] for r in proposals);projects={r['therapy_type'] for r in proposals}
    for rule in current_segments(company):
        value=rule['value']
        if not projects.intersection(value['therapy_types']) or rule['active_to']<=start or rule['active_from']>max(r['start'] for r in proposals):continue
        left,right=_bounds(value,start,end);ledger=Ledger(patient,company,value['therapy_types'],left,right,lock)
        history=ledger.occurrences(exclude_tasks,exclude_session)
        try:validate(value,history,proposals,rule['active_from'],rule['active_to'])
        except FrequencyViolation as error:
            from rehab.schedule_conflict_details import FrequencyConflict
            frappe.throw(str(error),FrequencyConflict)
        except (ValueError,TypeError,KeyError) as error:frappe.throw(str(error) if isinstance(error,ValueError) else '跨医嘱频次来源无效，须核对后继续。')


def assert_order_slot(order,start,end,exclude_tasks=(),exclude_session=None,lock=False):
    return assert_proposals(order.patient,order.company,[dict(key='proposed',therapy_type=order.therapy_type,start=get_datetime(start),end=get_datetime(end))],exclude_tasks,exclude_session,lock)


def session_gate(doc,method=None):
    # The original native session hook runs first and retains its CA gate.
    # Its structured v3 path already calls assert_order_slot. Older signed
    # orders must also respect a currently approved hospital-wide group rule.
    if not doc.get('rehab_order'):return
    order=frappe.get_doc('Rehab Order',doc.rehab_order)
    from rehab.state import STRUCTURED_CONTENT_SCHEMAS
    if order.get('content_schema') in STRUCTURED_CONTENT_SCHEMAS:return
    if not any(order.therapy_type in r['value']['therapy_types'] for r in current_segments(order.company)):return
    start,end=_actual(doc)
    assert_order_slot(order,start,end,exclude_session=doc.name,lock=True)


def assert_batch(orders,assignments,lock=False):
    from rehab.patient_history_scope import cohorts
    identities=cohorts([o.patient for o in orders.values()])
    groups={}
    for row in assignments:
        order=orders[row['rehab_order']];primary=identities[order.patient]['primary_patient'];groups.setdefault((primary,order.company),[]).append(dict(key=row['job'],therapy_type=order.therapy_type,start=get_datetime(row['starts_at']),end=get_datetime(row['ends_at'])))
    for (patient,company),rows in sorted(groups.items()):assert_proposals(patient,company,rows,lock=lock)


def _us(at,anchor):
    d=at-anchor;return d.days*86400000000+d.seconds*1000000+d.microseconds


def compile_limits(orders,order_alias,anchor,end):
    from rehab.patient_history_scope import cohorts
    identities=cohorts([o.patient for o in orders.values()])
    groups={};result={}
    for order in orders.values():groups.setdefault((identities[order.patient]['primary_patient'],order.company),[]).append(order)
    for (patient,company),members in sorted(groups.items()):
        projects={o.therapy_type for o in members}
        for rule in current_segments(company):
            value=rule['value'];chosen=[o for o in members if o.therapy_type in value['therapy_types']]
            if not chosen or rule['active_to']<=anchor or rule['active_from']>=end:continue
            left,right=_bounds(value,anchor,end);history=Ledger(patient,company,value['therapy_types'],left,right).occurrences()
            if len(result)>=100:frappe.throw('本次完整项目组合限额模型超过100组，请缩小范围。')
            key='g'+str(len(result));result[key]=dict(schema='rehab-group-limits-v1',orders=sorted(order_alias[o.name] for o in chosen),period_kind=value['period_kind'],period_days=value['period_days'],period_limit=value['period_limit'],gap_minutes=value['gap_minutes'],
                anchor_phase_days=(anchor.date()-date.fromisoformat(value['valid_from'])).days%value['period_days'],active_start_us=_us(rule['active_from'],anchor),active_end_us=_us(rule['active_to'],anchor),
                review_end_us=_us(datetime.combine(date.fromisoformat(value['review_due_on'])+timedelta(days=1),datetime.min.time()),anchor),history=[dict(start_us=_us(r['start'],anchor),end_us=_us(r['end'],anchor)) for r in history])
    return result
