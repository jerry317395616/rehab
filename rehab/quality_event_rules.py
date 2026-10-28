"""Occurrence clocks for linked clinical source candidates; no inferred event times."""
from datetime import date,datetime,time,timedelta


def _date(value):
    if isinstance(value,datetime):return value.date()
    if isinstance(value,date):return value
    return date.fromisoformat(str(value))


def _clock(value):
    if isinstance(value,timedelta):
        if not timedelta(0)<=value<timedelta(days=1):raise ValueError('invalid time')
        return value
    if isinstance(value,time):
        if value.tzinfo:raise ValueError('timezone is not hospital-local')
        return timedelta(hours=value.hour,minutes=value.minute,seconds=value.second,microseconds=value.microsecond)
    parsed=time.fromisoformat(str(value))
    if parsed.tzinfo:raise ValueError('timezone is not hospital-local')
    return timedelta(hours=parsed.hour,minutes=parsed.minute,seconds=parsed.second,microseconds=parsed.microsecond)


def session_time(day,clock):
    if day is None or clock is None or day=='' or clock=='':return None
    return datetime.combine(_date(day),time.min)+_clock(clock)


def assessment_time(value):
    if value is None or value=='':return None
    if isinstance(value,datetime):result=value
    else:
        # Date-only values do not establish the time of a clinical event.
        text=str(value)
        if ' ' not in text and 'T' not in text:raise ValueError('missing time')
        result=datetime.fromisoformat(text)
    if result.tzinfo:raise ValueError('timezone is not hospital-local')
    return result


def classify(value,start,end):
    if value is None:return 'Missing'
    if not isinstance(value,datetime) or value.tzinfo or not isinstance(start,datetime) or not isinstance(end,datetime) or start.tzinfo or end.tzinfo or end<start:
        raise ValueError('invalid occurrence interval')
    return 'Within' if start<=value<=end else 'Outside'


def order_matches(order,admission,session):
    return bool(order and order.get('patient')==admission['patient']==session.get('patient') and
        order.get('company')==admission['company']==session.get('company') and
        order.get('inpatient_record')==admission['name'] and order.get('care_setting') in ('Inpatient','Bedside') and
        order.get('therapy_type')==session.get('therapy_type'))


def assessment_matches(row,admission):
    return bool(row.get('patient')==admission['patient'] and row.get('company')==admission['company'] and
        row.get('inpatient_record')==admission['name'] and not row.get('patient_encounter') and
        row.get('care_setting') in ('Inpatient','Bedside') and row.get('status')=='Completed' and row.get('docstatus')==1)


def treatment_snapshot(session,order):
    at=session_time(session.get('start_date'),session.get('start_time'))
    if at is None:raise ValueError('治疗记录未登记实际时间。')
    return dict(session=dict(name=session.get('name'),patient=session.get('patient'),company=session.get('company'),
        therapy_type=session.get('therapy_type'),rehab_order=session.get('rehab_order'),docstatus=session.get('docstatus'),occurred_at=str(at)),
        order=dict(name=order.get('name'),patient=order.get('patient'),company=order.get('company'),therapy_type=order.get('therapy_type'),
        inpatient_record=order.get('inpatient_record'),care_setting=order.get('care_setting'),clinical_department=order.get('clinical_department'),status=order.get('status')))


def assessment_snapshot(task):
    """Freeze the archived event and a digest of its internally consistent score."""
    from rehab.assessment_rules import snapshot_from_task,score_responses,digest
    template=snapshot_from_task(task);responses=task.get('responses') or []
    if not 1<=len(responses)<=500:raise ValueError('归档评估项目数量无效。')
    answers=[dict(idx=r.get('idx'),answered=r.get('answered'),score=r.get('score') if r.get('answered') else None) for r in responses]
    _,total=score_responses(template,answers,complete=True)
    if digest(template)!=task.get('template_digest') or total!=task.get('total_score'):raise ValueError('归档量表版本或评分不一致。')
    at=assessment_time(task.get('assessed_at'));submitted=assessment_time(task.get('submitted_at'))
    if not at or not submitted or at>submitted:raise ValueError('归档评估实际发生或提交时间无效。')
    return dict(name=task.get('name'),patient=task.get('patient'),company=task.get('company'),department=task.get('department') or '',
        inpatient_record=task.get('inpatient_record'),patient_encounter=task.get('patient_encounter') or '',care_setting=task.get('care_setting'),
        status=task.get('status'),docstatus=task.get('docstatus'),assessed_at=str(at),submitted_at=str(submitted),
        template_digest=task.get('template_digest'),total_score=total,score_digest=digest([template,answers]))


def metric_assessment_snapshot(task):
    """Reproduce the existing metric-binding evidence, including legacy optional context."""
    from rehab.assessment_rules import snapshot_from_task,score_responses,digest
    if (task.get('docstatus')!=1 or task.get('status')!='Completed' or not task.get('submitted_at') or
        task.get('care_setting') not in ('Inpatient','Bedside') or task.get('patient_encounter')):
        raise ValueError('须使用已归档且属于住院或床旁的实际评估。')
    template=snapshot_from_task(task);responses=task.get('responses') or []
    if not 1<=len(responses)<=500:raise ValueError('归档评估项目数量无效。')
    answers=[dict(idx=r.get('idx'),answered=r.get('answered'),score=r.get('score') if r.get('answered') else None) for r in responses]
    _,score=score_responses(template,answers,complete=True)
    if digest(template)!=task.get('template_digest') or score!=task.get('total_score'):
        raise ValueError('归档量表版本或评分摘要无效。')
    content=[template,answers,task.get('conclusion'),task.get('recommendations'),str(task.get('submitted_at'))]
    value=dict(name=task.get('name'),patient=task.get('patient'),company=task.get('company'),department=task.get('department'),
        stage=task.get('stage'),template=task.get('template_name_snapshot'),template_digest=task.get('template_digest'),
        score=score,submitted_at=str(task.get('submitted_at')),content_digest=digest(content))
    if any(task.get(k) for k in ('inpatient_record','patient_encounter','assessed_at')):
        context={key:str(task.get(key) or '') for key in ('inpatient_record','patient_encounter','assessed_at')}
        value.update(context,content_digest=digest([*content,context]))
    return value
