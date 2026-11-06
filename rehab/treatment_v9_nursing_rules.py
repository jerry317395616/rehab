"""Nursing observations and responsibility transitions without clinical inference."""
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from rehab.clinical_v8_rules import text

VITALS = {'temperature': ('体温', '℃'), 'pulse': ('脉搏', '次/分'), 'respiration': ('呼吸', '次/分'),
          'systolic': ('收缩压', 'mmHg'), 'diastolic': ('舒张压', 'mmHg'), 'spo2': ('血氧饱和度', '%')}


def observation(value, now, complete=False):
    if not isinstance(value, dict):
        raise ValueError('护理观察格式无效。')
    raw = value.get('observed_at') or ''
    at = None
    if raw:
        try:
            at = datetime.fromisoformat(str(raw))
            if at.tzinfo or at > now:
                raise ValueError()
        except (TypeError, ValueError):
            raise ValueError('实际观察时间须为已经发生的医院本地时间。') from None
    elif complete:
        raise ValueError('请填写实际观察时间。')
    phase = value.get('phase') or ''
    if phase not in ('Before', 'During', 'After') and (complete or phase):
        raise ValueError('请选择治疗前、中或后的观察阶段。')
    reason = text(value.get('late_reason', ''), '补录原因与原始依据', False, 2000)
    if complete and at and (at.date() != now.date() or now-at > timedelta(minutes=15)) and not reason:
        raise ValueError('非即时或跨日护理观察须说明补录原因与原始依据。')
    vitals = value.get('vitals') or {}
    if not isinstance(vitals, dict) or set(vitals) - set(VITALS):
        raise ValueError('生命体征字段无效。')
    normalized = {}
    for key, raw_value in vitals.items():
        if raw_value in ('', None):
            continue
        try:
            number = Decimal(str(raw_value))
            if isinstance(raw_value, bool) or not number.is_finite() or number < 0 or number > 100000:
                raise ValueError()
        except (TypeError, ValueError, InvalidOperation):
            raise ValueError('请填写有效的实际测量值；未测量项保留为空。') from None
        normalized[key] = float(number)
    return dict(observed_at=str(at) if at else '', phase=phase,
                facts=text(value.get('facts', ''), '护理观察事实', complete, 8000), vitals=normalized,
                late_reason=reason, threshold_policy='未连接院内已审核阈值，不自动生成临床判断')


def handover_step(status, action, author, recipient, actor, professional, nurse):
    if action == 'accept' and status == 'Pending' and actor == recipient:
        return 'Accepted'
    if action == 'review' and status == 'Accepted' and actor == recipient and actor != author and professional:
        return 'Reviewed'
    if action == 'recheck' and status == 'Reviewed' and actor == author and nurse:
        return 'Rechecked'
    raise ValueError('本次责任或交接状态不支持该操作；必须由实际责任人依次完成。')


def unique_workload(rows):
    values = {}
    for row in rows:
        values.setdefault((row['kind'], row['name']), row)
    return list(values.values())
