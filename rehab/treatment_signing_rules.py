"""Validate the clinical source of a single-treatment acknowledgement.

This module does not grant access or verify an electronic signature.  Callers
must independently establish row/field permissions before loading the data.
"""
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation


def _time(value):
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise ValueError('治疗时间无效。') from None


def treatment_source(task, session, practitioner_user, records, require_tcm=False):
    """Fail closed on inconsistent, incomplete or ambiguous execution data.

    ``records`` contains all submitted TCM records for this task and their
    independently recomputed digest, not just a convenient first match.
    """
    if task.get('status') != 'Completed' or not task.get('name') or not task.get('therapy_session'):
        raise ValueError('仅已完成且关联原生治疗记录的任务可签署。')
    if not session or session.get('name') != task.get('therapy_session') or session.get('docstatus') != 1:
        raise ValueError('原生治疗记录不存在或未提交。')
    for key in ('patient', 'company', 'therapy_type', 'rehab_order'):
        if not task.get(key) or session.get(key) != task.get(key):
            raise ValueError('治疗任务与原生治疗记录不一致。')
    if session.get('rehab_treatment_task') != task.get('name'):
        raise ValueError('治疗记录未绑定当前任务。')
    if not task.get('assigned_to') or not session.get('practitioner') or practitioner_user != task.get('assigned_to'):
        raise ValueError('治疗记录的实际执行人与任务不一致。')
    try:
        duration = Decimal(str(session.get('duration')))
        if not duration.is_finite() or duration <= 0:
            raise ValueError
        clock = str(session.get('start_time'))
        hour, separator, rest = clock.partition(':')
        if not separator or not hour.isdigit() or int(hour) > 23:
            raise ValueError
        start = _time(str(session.get('start_date')) + ' ' + hour.zfill(2) + ':' + rest)
        end = start + timedelta(seconds=float(duration * 60))
        if start < _time(task.get('starts_at')) or end > _time(task.get('ends_at')):
            raise ValueError
    except (InvalidOperation, OverflowError, TypeError, ValueError):
        raise ValueError('实际治疗时段无效或超出排定时段。') from None
    if len(records) > 1 or (require_tcm and not records):
        raise ValueError('专项治疗记录缺失或存在多份，请先核对。')
    for record, calculated in records:
        if (record.get('kind') != 'TCM' or record.get('status') != 'Submitted'
                or record.get('docstatus') != 1 or record.get('treatment_task') != task.get('name')
                or record.get('recorded_by') != task.get('assigned_to')
                or any(record.get(k) != task.get(k) for k in ('patient', 'company', 'therapy_type', 'rehab_order'))
                or not record.get('content_digest') or record.get('content_digest') != calculated):
            raise ValueError('专项治疗记录不一致或摘要校验失败。')
    return True
