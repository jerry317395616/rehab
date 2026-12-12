"""Bounded staff-calendar estimates. Only booking can validate and reserve a slot."""

from collections import defaultdict
from datetime import datetime, time, timedelta


def horizon(effective, today, starts_on, ends_on):
    """Look ahead from the first possible assignment day, not the wall clock."""
    first = max(effective, today, datetime.combine(starts_on, time.min))
    last = first.date() + timedelta(days=6)
    if ends_on:
        last = min(last, ends_on)
    return first, datetime.combine(last + timedelta(days=1), time.min)


def calendar_hint(first, end, duration, days, shifts, tasks, *, structured=False):
    """Inputs are authorized project shifts and visible primary bookings only.

    None means the relevant data could not be verified. Empty iterables mean
    the query returned no records. An opening must fit inside a single shift.
    """
    result = dict(
        from_date=str(first.date()), through_date=str((end - timedelta(days=1)).date()),
        duration=duration, has_shift=None, first_gap=None, visible_booked_minutes=None,
        availability="unknown",
    )
    if end <= first:
        return dict(result, availability="outside", has_shift=False)
    busy = []
    if tasks is not None:
        for left, right in sorted(tasks):
            left, right = max(first, left), min(end, right)
            if left >= right:
                continue
            if busy and busy[-1][1] >= left:
                busy[-1] = (busy[-1][0], max(busy[-1][1], right))
            else:
                busy.append((left, right))
        seconds = sum((right - left).total_seconds() for left, right in busy)
        result["visible_booked_minutes"] = int(seconds / 60)
    if shifts is None or not duration or not 0 < duration <= 1440:
        return result
    if not shifts:
        return dict(result, availability="no_shift", has_shift=False)

    # There are at most 672 quarter-hour starts per person. Never concatenate
    # adjacent shifts; booking requires one verified shift covering the visit.
    span = timedelta(minutes=duration)
    available = set()
    for left, right in shifts:
        start = max(first, left)
        stop = min(end, right)
        tick = start.replace(minute=start.minute // 15 * 15, second=0, microsecond=0)
        if tick < start:
            tick += timedelta(minutes=15)
        while tick + span <= stop:
            finish = tick + span
            day_end = datetime.combine(tick.date() + timedelta(days=1), time.min)
            if tick.date() in days and (finish < day_end or (not structured and finish == day_end)):
                available.add(tick)
            tick += timedelta(minutes=15)
    if not available:
        return dict(result, availability="no_window", has_shift=False)
    if tasks is None:
        return dict(result, availability="shift_only", has_shift=True)
    index = 0
    for tick in sorted(available):
        while index < len(busy) and busy[index][1] <= tick:
            index += 1
        if index == len(busy) or busy[index][0] >= tick + span:
            return dict(result, availability="gap", has_shift=True, first_gap=str(tick))
    return dict(result, availability="occupied", has_shift=True)


def _visible_intervals(doctype, key, filters, first, end):
    from frappe.utils import get_datetime
    from rehab import charge_access as access

    check = {key, "starts_at", "ends_at", *filters}
    if not access.can(doctype, "read") or not check.issubset(access.fields(doctype, check)):
        return None
    rows = access.query(doctype, fields=[key, "starts_at", "ends_at"], filters={
        **filters, "starts_at": ["<", end], "ends_at": [">", first],
    }, limit=5001)
    if len(rows) > 5000:
        return None  # A truncated calendar must not be presented as free time.
    grouped = defaultdict(list)
    for row in rows:
        grouped[row[key]].append((get_datetime(row.starts_at), get_datetime(row.ends_at)))
    return grouped


def estimates(order, team, users, effective):
    """Two batched, permission-filtered reads for at most 50 eligible staff."""
    import frappe
    from frappe.utils import get_datetime, getdate, now_datetime
    from rehab.booking_console import duration_for_booking
    from rehab.prescription_policy import rules
    from rehab.scheduling_rules import ACTIVE
    from rehab.team_mentoring import active_member
    from rehab.therapy_resources import uses_staff

    if not users:
        return {}
    unknown = dict(availability="unknown", has_shift=None, visible_booked_minutes=None)
    messages = list(frappe.local.message_log or [])
    try:
        if not uses_staff(order):
            return {user: dict(unknown, availability="no_staff") for user in users}
        prescription = rules(order)
        duration = duration_for_booking(order, prescription)
        if not duration or not 0 < duration <= 1440:
            return {user: dict(unknown, availability="no_duration") for user in users}
        first, end = horizon(effective, now_datetime(), getdate(order.start_date),
                             getdate(order.end_date) if order.end_date else None)
        if prescription:
            first = max(first, get_datetime(prescription["risk"]["assessed_at"]))
        shifts = _visible_intervals("Rehab Staff Shift", "therapist", dict(
            therapist=["in", users], company=order.company, department=order.clinical_department,
            therapy_type=order.therapy_type, enabled=1, verified_by=["is", "set"],
            credential_reference=["!=", ""],
        ), first, end)
        tasks = _visible_intervals("Rehab Treatment Task", "assigned_to", dict(
            assigned_to=["in", users], company=order.company, status=["in", list(ACTIVE)],
        ), first, end)
        weekdays = prescription["weekdays"] if prescription else range(7)
        dates = [first.date() + timedelta(days=i) for i in range(7)]
        return {
            user: calendar_hint(
                first, end, duration,
                {day for day in dates if day < end.date() and day.weekday() in weekdays
                 and active_member(team, user, day, day)},
                shifts[user] if shifts is not None else None,
                tasks[user] if tasks is not None else None,
                structured=bool(prescription),
            ) for user in users
        }
    except (frappe.PermissionError, frappe.ValidationError):
        # Optional workload information never grants access or removes a
        # person who has already passed the mandatory assignment checks.
        return {user: unknown.copy() for user in users}
    finally:
        frappe.local.message_log = messages


def priority(person):
    gap = person.get("first_gap")
    if not gap:
        return (1, "", 0)
    return (0, gap, person["visible_booked_minutes"])
