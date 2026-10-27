"""Half-open capacity accounting; independent of patient or appointment data."""
from collections import defaultdict
from datetime import timedelta
import math


def capacity(overlap, value):
    if overlap not in (0, 1, False, True):
        raise ValueError('医疗服务单元的并行设置无效。')
    if not overlap:
        return 1
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 10000:
        raise ValueError('医疗服务单元的并行容量无效。')
    return value


def _events(periods, lower, upper):
    events = defaultdict(int)
    for left, right in periods:
        if not left or not right or left >= right:
            raise ValueError('资源占用时段无效，无法验证容量。')
        left, right = max(left, lower), min(right, upper)
        if left < right:
            events[left] += 1
            events[right] -= 1
    return events


def fits(existing, proposals, limit):
    """Old overcapacity outside the proposed windows does not block new work."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10000 or not proposals:
        raise ValueError('容量或新增时段无效。')
    lower = min(left for left, _ in proposals)
    upper = max(right for _, right in proposals)
    old, new = _events(existing, lower, upper), _events(proposals, lower, upper)
    count_old = count_new = 0
    for point in sorted(set(old) | set(new)):
        count_old += old[point]
        count_new += new[point]
        if count_new and count_old + count_new > limit:
            return False
    return True


def solver_busy(periods, anchor, horizon_minutes, limit):
    """Conservative minute-grid segments, retaining multiplicity and half-open ends."""
    if isinstance(horizon_minutes, bool) or not isinstance(horizon_minutes, int) or not 1 <= horizon_minutes <= 31 * 1440:
        raise ValueError('排程范围无效。')
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10000:
        raise ValueError('容量无效。')
    end = anchor + timedelta(minutes=horizon_minutes)
    discrete = []
    for left, right in periods:
        if not left or not right or left >= right:
            raise ValueError('资源占用时段无效，无法验证容量。')
        if left >= end or right <= anchor:
            continue
        lo = max(0, math.floor((left-anchor).total_seconds()/60))
        hi = min(horizon_minutes, math.ceil((right-anchor).total_seconds()/60))
        if lo < hi:discrete.append((lo, hi))
    events = defaultdict(int)
    for lo, hi in discrete:events[lo] += 1;events[hi] -= 1
    result = [];current = 0;previous = None
    for point in sorted(events):
        demand = min(current, limit)
        if previous is not None and previous < point and demand:
            if result and result[-1][1] == previous and result[-1][2] == demand:result[-1][1] = point
            else:result.append([previous, point, demand])
        current += events[point];previous = point
    return result
