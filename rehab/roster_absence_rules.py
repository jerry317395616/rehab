"""Site-local half-open intervals for HR leave and travel."""
from datetime import datetime, time, timedelta

DAY = timedelta(days=1)


def clock(value):
    if isinstance(value, timedelta):
        if value < timedelta() or value >= DAY:
            raise ValueError("请填写有效的半天请假时间。")
        value = (datetime.min + value).time()
    if isinstance(value, str):
        value = time.fromisoformat(value)
    if not isinstance(value, time) or value.tzinfo or value.second or value.microsecond:
        raise ValueError("半天请假时间须精确到分钟。")
    return value


def partial(start, end):
    start, end = clock(start), clock(end)
    if end <= start or datetime.combine(datetime.min.date(), end) - datetime.combine(datetime.min.date(), start) > DAY / 2:
        raise ValueError("半天请假的结束须晚于开始，且时长最多 12 小时。")
    return start, end


def leave_periods(start, end, half_day, times, holidays):
    """The last date is inclusive; legacy half-days without timing are flagged."""
    current = start
    while current <= end:
        if current not in holidays:
            uncertain = current == half_day and not times
            if current == half_day and times:
                yield datetime.combine(current, times[0]), datetime.combine(current, times[1]), False
            else:
                yield datetime.combine(current, time.min), datetime.combine(current + DAY, time.min), uncertain
        current += DAY


def trip_period(legs):
    if not legs or any(not start or not end or end <= start for start, end in legs):
        raise ValueError("出差行程须有完整的出发和到达时间。")
    return min(start for start, _ in legs), max(end for _, end in legs)


def remaining(start, end, unavailable):
    cursor = start
    for left, right in sorted(unavailable):
        if right <= cursor or left >= end:
            continue
        if cursor < left:
            yield cursor, left
        cursor = max(cursor, right)
        if cursor >= end:
            return
    if cursor < end:
        yield cursor, end
