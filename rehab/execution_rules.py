"""Actual execution facts are independent of receipt, signing and charging."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime,timedelta
import math

SCHEMA='onsite-execution-v1'
RUN='Rehab Treatment Execution'
OBSERVATION='Rehab Execution Observation'
UNITS=('次','分钟','组','米','步','个','小时','穴','壮','部位')
_action=ContextVar('rehab_execution_action',default=None)

@contextmanager
def operation(value):
    token=_action.set(value)
    try:yield
    finally:_action.reset(token)

def action():return _action.get()

def start_availability(task, now):
    try:
        start, end, accepted = (datetime.fromisoformat(str(task.get(key)))
                                for key in ('starts_at', 'ends_at', 'accepted_at'))
        opens = max(start, accepted)
        if opens >= end:
            return {'reason': '预约时段或接单时间有误，请核对本次治疗任务。'}
        if now >= end:
            return {'reason': f'预约时段已于 {end:%Y-%m-%d %H:%M:%S} 结束，请先处理原预约。'}
        if now < opens:
            return {'reason': f'还未到治疗开始时间，请于医院时间 {opens:%Y-%m-%d %H:%M:%S} 开始。',
                    'refresh_after_ms': math.ceil((opens - now).total_seconds() * 1000)}
        return {'refresh_after_ms': math.ceil((end - now).total_seconds() * 1000)}
    except (TypeError, ValueError):
        return {'reason': '预约时段或接单时间有误，请核对本次治疗任务。'}


def start_window(task,now):
    if reason := start_availability(task, now).get('reason'):
        raise ValueError(reason)

def projected_finish(task, prescription, started):
    """A fixed dose begins at the actual start. Never shrink it to the remaining slot."""
    start = datetime.fromisoformat(str(task.get("starts_at")))
    end = datetime.fromisoformat(str(task.get("ends_at")))
    if not prescription or prescription["duration_min"] != prescription["duration_max"]:
        return end
    duration = timedelta(minutes=prescription["duration_min"])
    if duration <= timedelta(0) or end - start != duration or not start <= started < end:
        raise ValueError("预约与固定治疗时长不一致，请核对原医嘱和预约。")
    finish = started + duration
    if finish.date() != started.date():
        raise ValueError("本次治疗无法在当天完成，请重新安排。")
    if finish > end and (task.get("rehab_group_session") or task.get("native_appointment")):
        raise ValueError("团体场次或关联挂号的剩余时段不足，请协调后重新安排。")
    return finish


def join_clinical_notices(notices):
    """Keep complete warnings intact and separate fragments only when needed."""
    result = ''
    for item in notices:
        notice = item.strip()
        if not notice:
            continue
        if result and result[-1] not in '。！？；.!?;':
            result += '；'
        result += notice
    return result


def end_values(amount,unit,result,reaction,interrupted=False):
    if isinstance(amount,bool):raise ValueError('实际完成量无效。')
    try:number=float(amount)
    except (ValueError,TypeError):raise ValueError('请填写有效的实际完成量。') from None
    if not math.isfinite(number) or number<0 or (not interrupted and number<=0):raise ValueError('实际完成量无效。')
    if unit not in UNITS:raise ValueError('请选择有效的实际量单位。')
    for value,label in ((result,'本次结果或中断经过'),(reaction,'患者反应')):
        if not isinstance(value,str) or not value.strip() or len(value)>4000:raise ValueError('请填写'+label+'，最多4000字。')
    return number,unit,result.strip(),reaction.strip()

def interval_matches(run,start,end):
    if not run or run.get('status')!='Ended' or not run.get('actual_end'):return False
    a=datetime.fromisoformat(str(run.get('actual_start')));b=datetime.fromisoformat(str(run.get('actual_end')))
    return abs(a-start)<=timedelta(microseconds=1) and abs(b-end)<=timedelta(microseconds=1)
