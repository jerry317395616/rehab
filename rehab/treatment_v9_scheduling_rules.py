"""V9 scheduling presentation preferences and administrative arrival rules."""
from datetime import datetime, timedelta


def preferences(value):
    allowed = {'view', 'start_hour', 'end_hour', 'slot_minutes', 'scope', 'department', 'area'}
    if not isinstance(value, dict) or set(value) - allowed:
        raise ValueError('个人显示偏好包含未知字段。')
    result = dict(view='therapist', start_hour=8, end_hour=18, slot_minutes=30,
                  scope='visible', department='', area='', **{})
    result.update(value)
    if result['view'] not in ('therapist', 'patient', 'group', 'resource', 'outpatient', 'events', 'hr'):
        raise ValueError('排程视图无效。')
    if result['scope'] not in ('mine', 'visible'):
        raise ValueError('排程责任范围无效。')
    for key in ('start_hour', 'end_hour', 'slot_minutes'):
        v = result[key]
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError('显示时间须为整数。')
    if not 0 <= result['start_hour'] < result['end_hour'] <= 24:
        raise ValueError('个人排程视窗范围无效。')
    if result['slot_minutes'] not in (5, 10, 15, 30, 60):
        raise ValueError('请选择有效的显示步长。')
    for key in ('department', 'area'):
        if not isinstance(result[key], str) or len(result[key]) > 140:
            raise ValueError('显示筛选条件无效。')
    return result


def expand_rows(data):
    """Expand explicit occurrences; no first-occurrence authorization is reused."""
    rows = data.get('rows')
    if rows is None:
        row = data.get('row') or {k: data[k] for k in ('rehab_order', 'assigned_to', 'starts_at', 'ends_at', 'room', 'equipment', 'therapy_team', 'native_appointment') if k in data}
        repeat = data.get('repeat') or {}
        count = repeat.get('count', 1)
        interval = repeat.get('interval_days', 1)
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 30:
            raise ValueError('周期每批支持 1 至 30 次。')
        if isinstance(interval, bool) or not isinstance(interval, int) or not 1 <= interval <= 30:
            raise ValueError('周期间隔支持 1 至 30 天。')
        if count > 1 and row.get('native_appointment'):
            raise ValueError('同一原生预约不能用于多次周期安排。')
        rows = []
        for index in range(count):
            current = dict(row)
            if index:
                for field in ('starts_at', 'ends_at'):
                    current[field] = str(datetime.fromisoformat(str(row[field])) + timedelta(days=index * interval))
            rows.append(current)
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100 or any(not isinstance(r, dict) for r in rows):
        raise ValueError('每批须包含 1 至 100 条明确安排。')
    return rows


def arrival_transition(status, action):
    permitted = {'checkin_call': ({'Waiting', 'Called'}, 'Called'),
                 'checkin_present': ({'Called', 'Waiting'}, 'Present'),
                 'checkin_miss': ({'Called'}, 'Missed'),
                 'checkin_requeue': ({'Missed'}, 'Waiting'),
                 'checkin_cancel': ({'Waiting', 'Called', 'Missed', 'Present'}, 'Cancelled')}
    if action not in permitted or status not in permitted[action][0]:
        raise ValueError('当前候诊状态不支持本次操作，请刷新核对。')
    return permitted[action][1]


def arrival_time(value, now, day):
    try:
        at = datetime.fromisoformat(str(value)) if value else now
    except (ValueError, TypeError):
        raise ValueError('实际到达时间无效。') from None
    if at.tzinfo or at > now or str(at.date()) != str(day)[:10]:
        raise ValueError('到达时间须为预约当日已实际发生的站点本地时间。')
    return at


def mask_name(name):
    name = str(name or '').strip()
    return name[0] + '＊' * min(max(len(name) - 1, 1), 3) if name else '候诊患者'


def appointment_signature(task):
    from rehab.assessment_rules import digest
    return digest({k: str(task.get(k) or '') for k in ('name', 'patient', 'company', 'rehab_order', 'assigned_to', 'starts_at', 'ends_at', 'room', 'equipment', 'therapy_team')})


def prior_arrival(value, bookings):
    """Only an arrival proven to belong to a superseded booking can be replaced."""
    import json
    if len(bookings) < 2 or bookings[-1].action not in ('Rescheduled', 'Transferred'):
        return False
    recorded = datetime.fromisoformat(str(value['recorded_at']))
    for row, following in zip(bookings, bookings[1:]):
        if value.get('booking') and row.name != value['booking']:
            continue
        if row.action != 'Adopted' and datetime.fromisoformat(str(row.recorded_at)) > recorded:
            continue
        if recorded > datetime.fromisoformat(str(following.recorded_at)):
            continue
        if appointment_signature(json.loads(row.source_json)) == value['source_signature']:
            return True
    return False
