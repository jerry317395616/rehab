"""Canonical local clinical occurrences; no permissions or treatment authorization."""
from datetime import datetime,timedelta
from decimal import Decimal,InvalidOperation,ROUND_HALF_UP
import json
from rehab.execution_rules import SCHEMA
from rehab.onsite_rules import digest

class HistoryError(ValueError):pass

def fail():raise HistoryError('实际执行、排程或原生记录的来源不完整或不一致，请先核对；不能按零历史放行。')

def instant(value):
    if value in (None,''):fail()
    try:result=value if isinstance(value,datetime) else datetime.fromisoformat(str(value))
    except (ValueError,TypeError):fail()
    if result.tzinfo:fail()
    return result

def native_interval(session):
    try:
        clock=str(session.get('start_time'));hour,sep,rest=clock.partition(':')
        if not sep or not hour.isdigit() or not 0<=int(hour)<=23:fail()
        start=instant(str(session.get('start_date'))+' '+hour.zfill(2)+':'+rest)
        duration=Decimal(str(session.get('duration')))
        if not duration.is_finite() or duration<=0:fail()
        # Float precision9 stores minutes. A microsecond is the source time
        # resolution; round once using the same rule as MariaDB ROUND().
        micros=(duration*60000000).quantize(Decimal(1),rounding=ROUND_HALF_UP)
        end=start+timedelta(microseconds=int(micros))
        if end<=start:fail()
        return start,end
    except (InvalidOperation,ValueError,TypeError,OverflowError):fail()

def run_period(task,run,as_of):
    """Physical closed interval, or explicitly open reservation lower bound.

    An open reservation end is never represented as an actual finish. Neither
    an ended nor an interrupted run proves clinical completion or a charge.
    """
    try:
        now=instant(as_of)
        if not run.get('name') or run.get('schema_version')!=SCHEMA or run.get('treatment_task')!=task.get('name'):fail()
        if any(not run.get(k) or run.get(k)!=task.get(k) for k in ('patient','company','rehab_order')):fail()
        if not run.get('actor') or run.get('actor')!=task.get('assigned_to'):fail()
        if task.get('status') not in ('Accepted','Completed','Not Completed'):fail()
        state=run.get('status')
        if state not in ('Running','Ended','Interrupted') or (task.get('status')=='Completed' and state!='Ended'):fail()
        value=json.loads(run.get('snapshot_json') or '{}');context=value['context'];frozen=context['task']
        if context.get('schema')!='onsite-check-v1' or frozen.get('status')!='Accepted':fail()
        if digest(context)!=run.get('context_digest'):fail()
        if any(frozen.get(k)!=task.get(k) for k in ('name','patient','company','rehab_order','assigned_to','room','equipment')):fail()
        if 'equipment_asset' in frozen and (frozen.get('equipment_asset') or None)!=(task.get('equipment_asset') or None):fail()
        if (context['episode']['name']!=run.get('episode') or context['encounter']!=run.get('encounter_key') or
            context['order']['name']!=run.get('rehab_order') or context['patient']['name']!=run.get('patient') or
            not run.get('identity_check') or not run.get('risk_check')):fail()
        planned_start=instant(task.get('starts_at'));planned_end=instant(task.get('ends_at'));accepted=instant(task.get('accepted_at'))
        if (planned_start!=instant(frozen['starts_at']) or planned_end!=instant(frozen['ends_at']) or
            accepted!=instant(frozen['accepted_at']) or planned_end<=planned_start):fail()
        start=instant(run.get('actual_start'))
        if not planned_start<=start<planned_end or start<accepted or start>now:fail()
        actual_end=None
        if state=='Running':
            if run.get('actual_end'):fail()
            projected = instant(value.get("projected_end") or planned_end)
            if projected not in (planned_end, start + (planned_end - planned_start)):
                fail()
            end=max(planned_end,projected,now)
        else:
            actual_end=instant(run.get('actual_end'))
            if actual_end<=start or actual_end>now:fail()
            end=actual_end
        return dict(start=start,end=end,actual_start=start,actual_end=actual_end,open=state=='Running',
            execution_status=state,source='actual-execution',interrupted=state=='Interrupted')
    except (KeyError,TypeError,ValueError,OverflowError):fail()

def matches_checked_extension(task, run, session, prescription, now):
    """Only the exact, previously reserved fixed-dose overrun can complete."""
    from rehab.execution_rules import projected_finish
    if (not run or run.get('status') != 'Ended' or task.get('execution_schema') != SCHEMA
            or task.get('status') != 'Accepted' or session.get('rehab_treatment_task') != task.get('name')):
        return False
    try:
        period = run_period(task, run, now)
        start, end = native_interval(session)
        reserved = instant(json.loads(run.get('snapshot_json'))['projected_end'])
        return (start == period['start'] and end > instant(task.get('ends_at'))
                and end == period['actual_end'] == reserved == projected_finish(task, prescription, start))
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def match_native(period,session):
    start,end=native_interval(session)
    if period['open'] or period['interrupted'] or not period['actual_end']:fail()
    if abs(start-period['start'])>timedelta(microseconds=1) or abs(end-period['actual_end'])>timedelta(microseconds=1):fail()
    return start,end

def unique_runs(rows):
    result={}
    for row in rows:
        key=row.get('treatment_task')
        if not key or key in result:fail()
        result[key]=row
    return result
