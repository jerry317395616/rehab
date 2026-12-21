"""Aggregate only the authorized portion of a treatment calendar, without patient data."""

from collections import Counter, defaultdict

from rehab.assignment_rules import date_time
from rehab.schedule_view_rules import OCCUPIED


def _merge(rows):
    periods = sorted((r["start_minute"], r["end_minute"]) for r in rows)
    result = []
    for start, end in periods:
        if end <= start:
            continue
        if result and result[-1][1] >= start:
            result[-1] = (result[-1][0], max(result[-1][1], end))
        else:
            result.append((start, end))
    return result


def _minutes(periods):
    return sum(b - a for a, b in periods)


def _overlap(shifts, occupied):
    # Half-open intervals. A group visit and overlapping project shifts count only once.
    i = j = 0
    result = 0
    while i < len(shifts) and j < len(occupied):
        a, b = shifts[i]
        c, d = occupied[j]
        result += max(0, min(b, d) - max(a, c))
        if b < d:
            i += 1
        else:
            j += 1
    return result


def _totals(rows, now):
    counts = Counter(r["status"] for r in rows)
    overdue = sum(
        r["status"] in ("Scheduled", "Accepted") and date_time(r["ends_at"]) <= now for r in rows
    )
    return dict(
        total=len(rows),
        pending=counts["Scheduled"] + counts["Accepted"],
        completed=counts["Completed"],
        cancelled=counts["Cancelled"],
        missed=counts["Not Completed"],
        overdue=overdue,
        issues=overdue + counts["Not Completed"],
    )


def summarize(day):
    now = date_time(day["now"])
    records = day["records"]
    grouped = defaultdict(list)
    for row in records:
        grouped[row["assigned_to"] or "__unassigned__"].append(row)
    staff = []
    for calendar in day["rows"]:
        key = calendar["key"]
        tasks = grouped[key]
        shifts = _merge(calendar["shifts"]) if day["shifts_available"] else []
        busy = _merge(r for r in tasks if r["status"] in OCCUPIED)
        if not shifts and not tasks:
            continue
        capacity = _minutes(shifts)
        used = _overlap(shifts, busy)
        staff.append(
            dict(
                key=key,
                label=calendar["label"],
                **_totals(tasks, now),
                shift_minutes=round(capacity) if day["shifts_available"] else None,
                busy_minutes=round(_minutes(busy)),
                outside_minutes=round(_minutes(busy) - used) if day["shifts_available"] else None,
                load=round(100 * used / capacity, 1) if capacity else None,
            )
        )
    staff.sort(key=lambda r: (-r["issues"], -(r["load"] or 0), -r["busy_minutes"], r["key"]))
    return dict(
        date=day["date"],
        timezone=day["timezone"],
        now=day["now"],
        totals=_totals(records, now),
        staff=staff,
        shifts_available=day["shifts_available"],
    )
