"""Validation for independently recorded treatment workflow facts."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
from rehab.clinical_v8_rules import object_value, text

KINDS = {'SchedulePreference','ScheduleBatch','Arrival','ArrivalHelp','NursingObservation',
         'NursingHandoff','LateEntry','RecordAmendment','Output','PatientConfirmation','InterruptDraft','FeeIntent'}
STATES = {'Draft','Returned','Pending Review','Pending Signature','Active','Ready','Completed','Partial',
          'Failed','Waiting','Called','Present','Missed','Cancelled','Pending','Accepted','Reviewed',
          'Rechecked','Unable','Requested','Prepared','Superseded','Rejected'}
EDITABLE = {'Draft','Returned','Active','Waiting','Called','Present','Missed','Pending','Accepted','Reviewed'}

def actual_period(start, end, now):
    try:
        start, end, now = (datetime.fromisoformat(str(v)) for v in (start,end,now))
        if any(v.tzinfo for v in (start,end,now)) or end <= start or end > now:
            raise ValueError()
    except (ValueError,TypeError):
        raise ValueError('请填写真实发生且结束晚于开始的医院时区时间，不能登记未来执行。') from None
    return start,end

def quantity(amount,unit):
    try:
        value=Decimal(str(amount))
        if not value.is_finite() or value < 0 or value > 100000: raise ValueError()
    except (InvalidOperation,ValueError,TypeError):raise ValueError('实际量须为明确的非负数。') from None
    return str(value),text(unit,'实际量单位',True,40)

def independent_review(author,reviewer,actor,status):
    if status!='Pending Review' or actor!=reviewer or author==actor:
        raise ValueError('须由指定的另一位专业复核人员本人处理待复核版本。')

def export_fields(values):
    allowed={'name','task','patient','patient_name','encounter','episode','therapy_type','actor_name','status',
             'actual_start','actual_end','recorded_at','amount','unit','result','reaction','reason'}
    if not isinstance(values,list) or not values or len(values)!=len(set(values)) or set(values)-allowed:
        raise ValueError('请明确选择允许导出的执行台账字段。')
    return values

def observation(value,now):
    value=object_value(value)
    observed=text(value.get('observed_at'),'实际观察时间',True,40)
    try:
        at=datetime.fromisoformat(observed);current=datetime.fromisoformat(str(now))
        if at.tzinfo or at>current:raise ValueError()
    except (TypeError,ValueError):raise ValueError('观察时间须为医院时区的真实已发生时间。') from None
    phase=value.get('phase')
    if phase not in ('Before','During','After'):raise ValueError('请选择治疗前、中或后的观察阶段。')
    late=text(value.get('late_reason',''),'补录说明',False,2000)
    if at.date()<current.date() and not late:raise ValueError('跨日观察补录须说明原因。')
    vitals=value.get('vitals') or []
    if not isinstance(vitals,list) or len(vitals)>20:raise ValueError('生命体征最多记录20项。')
    normalized=[]
    for row in vitals:
        if not isinstance(row,dict):raise ValueError('生命体征格式无效。')
        normalized.append({key:text(row.get(key),label,True,100) for key,label in
                           [('name','指标'),('value','实测值'),('unit','单位')]})
    return dict(observed_at=observed,phase=phase,facts=text(value.get('facts'),'观察事实',True,8000),
                vitals=normalized,late_reason=late,threshold_policy='未连接医院已审核阈值，不自动生成临床判断')
