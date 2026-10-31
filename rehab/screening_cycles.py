"""Resolve immutable screening cycles without modifying historical case keys."""
from rehab.assessment_rules import digest

MAX_CYCLES = 1000


def first_key(rule, admission):
    return digest([rule, admission])


def next_key(previous):
    return digest(['rehab-screening-followup-v1', previous])


def ordered_cases(rows, rule, admission):
    if len(rows) > MAX_CYCLES:
        raise ValueError('同次住院的筛查记录超过完整核对范围，请联系管理员。')
    if not rows:
        return []
    by_key = {}
    names = set()
    for row in rows:
        name, key = row.get('name'), row.get('case_key')
        if not name or not key or name in names or key in by_key:
            raise ValueError('筛查记录关联不完整，请联系管理员核对。')
        names.add(name); by_key[key] = name
    ordered = []; visited = set()
    key = first_key(rule, admission)
    while key in by_key:
        name = by_key[key]
        if name in visited:
            raise ValueError('筛查记录关联异常，请联系管理员核对。')
        ordered.append(name); visited.add(name); key = next_key(name)
    if len(ordered) != len(rows):
        raise ValueError('筛查记录关联不完整，请联系管理员核对。')
    return ordered
