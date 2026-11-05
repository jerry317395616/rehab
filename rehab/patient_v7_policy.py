"""Pure V7 workspace validation and honest status projections."""
from datetime import datetime
import re


def identifier(value, label='业务编号', optional=False):
    if optional and value in (None, ''): return ''
    if not isinstance(value, str) or not value.strip() or len(value) > 160:
        raise ValueError(label + '格式无效。')
    return value.strip()


def mapping(value):
    if not isinstance(value, dict) or len(value) > 40: raise ValueError('办理内容无效。')
    return value


def request_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-fA-F-]{36}', value):
        raise ValueError('请使用本次操作的原始请求编号。')
    from uuid import UUID
    return str(UUID(value))


def period(start, end):
    try:
        start, end = datetime.fromisoformat(str(start)), datetime.fromisoformat(str(end))
        if start.tzinfo or end.tzinfo or end <= start: raise ValueError()
    except (ValueError, TypeError): raise ValueError('请填写医院时区内有效的起止时间。') from None
    return start, end


def pause_scope(value):
    dimension=value.get('scope_dimension')
    required={'patient':None,'project':'therapy_type','order':'rehab_order','task':'treatment_task','therapist':'therapist'}
    if dimension not in required:raise ValueError('请明确选择暂停维度，不能以空对象暂停整位患者。')
    if required[dimension] and not value.get(required[dimension]):raise ValueError('请填写该暂停维度对应的实际对象。')
    if dimension=='patient' and any(value.get(k) for k in ('therapy_type','rehab_order','treatment_task','therapist')):
        raise ValueError('整次就诊暂停不能混入其他限定对象，请明确核对所选范围。')
    identifier(value.get('reason_category'),'暂停原因类别')
    period(value.get('scope_starts_at'),value.get('scope_ends_at'))
    return value


def independent_states(order, tasks, signatures=None, fees=None):
    return dict(order=order.get('status'), ca_verified=bool(order.get('signature_verified')),
                executions=[t.get('status') for t in tasks], signatures=signatures,
                fees=fees, billing_confirmed=False)
