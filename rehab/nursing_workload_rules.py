"""Deterministic aggregation of already-authorized nursing source documents."""
from collections import Counter
from datetime import datetime


def period_key(value, period):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    day = value.date()
    if period == 'day':return day.isoformat()
    if period == 'week':
        year, week, _ = day.isocalendar()
        return f'{year:04d}-W{week:02d}'
    if period == 'month':return f'{day.year:04d}-{day.month:02d}'
    if period == 'year':return str(day.year)
    raise ValueError('统计周期无效。')


def aggregate(records, fields, period, maximum=2000):
    counts = Counter((period_key(doc.get('completed_at'), period), *(doc.get(key) for key in fields)) for doc in records)
    if len(counts) > maximum:raise ValueError('统计结果超过 2000 组，请缩小日期范围或统计维度。')
    ordered = sorted(counts.items(), key=lambda item: tuple('' if value is None else str(value) for value in item[0]))
    return [{'period': key[0], **dict(zip(fields, key[1:])), 'completed': count} for key, count in ordered]
