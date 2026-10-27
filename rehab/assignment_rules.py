"""Time-scoped operational routing; never changes clinical order content."""
from datetime import datetime, timedelta
from math import ceil


def date_time(value):
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def selected(rows, starts_at):
    when = date_time(starts_at)
    applicable = [r for r in rows if date_time(r['effective_from']) <= when]
    latest = max(applicable, key=lambda r: int(r['revision'])) if applicable else None
    return latest if latest and latest['action'] == 'Set' else None


def matches(rows, assigned_to, therapy_team, starts_at):
    rule = selected(rows, starts_at)
    return not rule or (rule['assigned_to'] == assigned_to and
        (rule['team_mode'] == 'Keep' or (rule.get('therapy_team') or '') == (therapy_team or '')))


def domains(rows, values, anchor, grid, assigned_to, therapy_team):
    """Intersect grid start domains with routing windows, without enumerating minutes."""
    anchor = date_time(anchor)
    cuts = sorted({ceil((date_time(r['effective_from']) - anchor).total_seconds() / (60 * grid)) * grid for r in rows})
    result = []
    for low, high in values:
        boundaries = [low, *(v for v in cuts if low < v <= high), high + grid]
        for left, right in zip(boundaries, boundaries[1:]):
            if matches(rows, assigned_to, therapy_team, anchor + timedelta(minutes=left)):
                if result and left <= result[-1][1] + grid:
                    result[-1][1] = right - grid
                else:
                    result.append([left, right - grid])
    return result
