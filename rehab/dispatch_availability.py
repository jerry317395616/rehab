"""Bounded staff-calendar estimates. Only booking can validate and reserve a slot."""

from collections import defaultdict
from datetime import datetime, time, timedelta


def horizon(effective, today, starts_on, ends_on):
    """Look ahead from the first possible assignment day, not the wall clock."""
    first = max(effective, today.replace(second=0, microsecond=0), datetime.combine(starts_on, time.min))
    last = first.date() + timedelta(days=6)
    if ends_on:
        last = min(last, ends_on)
    return first, datetime.combine(last + timedelta(days=1), time.min)


def calendar_hint(first, end, duration, days, shifts, tasks, *, structured=False,
                  expires=None, fixed=None, conflicts=None, permitted=None):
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

    # Check exact fixed starts or at most 672 quarter-hour starts. Never concatenate
    # adjacent shifts; booking requires one verified shift covering the visit.
    span = timedelta(minutes=duration)
    available = set()
    for left, right in shifts:
        start = max(first, left)
        stop = min(end, right)
        if fixed is not None:
            ticks = (at for at in fixed if start <= at and at + span <= stop)
        else:
            base = start.replace(minute=start.minute // 15 * 15, second=0, microsecond=0)
            if base < start:
                base += timedelta(minutes=15)
            step = timedelta(minutes=15)
            ticks = (base + i * step for i in range((stop - span - base) // step + 1))
        for tick in ticks:
            finish = tick + span
            if expires and finish.date() > expires:
                continue
            day_end = datetime.combine(tick.date() + timedelta(days=1), time.min)
            if tick.date() in days and (finish < day_end or (not structured and finish == day_end)):
                available.add(tick)
    if not available:
        return dict(result, availability="no_window", has_shift=False)
    if tasks is None:
        return dict(result, availability="shift_only", has_shift=True)
    # Only visible primary bookings contribute to the displayed workload. A conflicting
    # patient, collaborator or native appointment can rule out a start without disclosing it.
    if conflicts is not None:
        # A resource-only booking can have a named coordinator without occupying the person.
        # The actual calendar also supersedes planned intervals after a session has ended.
        busy = sorted(conflicts)
    index = 0
    restricted = False
    for tick in sorted(available):
        while index < len(busy) and busy[index][1] <= tick:
            index += 1
        if index == len(busy) or busy[index][0] >= tick + span:
            if permitted and not permitted(tick, tick + span):
                restricted = True
                continue
            return dict(result, availability="gap", has_shift=True, first_gap=str(tick))
    if restricted:
        return dict(result, availability="frequency", has_shift=True)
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


def _conflicts(order, users, first, end):
    """Check the same private calendars as booking. Never include these rows or totals in the response."""
    from frappe.utils import get_datetime
    from rehab.execution_history import occupancy
    from rehab.native_calendar import appointments, therapy_sessions
    from rehab.patient_history_scope import expanded
    from rehab.roster_absence import calendar

    patients = set(expanded([order.patient]))
    shared, by_person = [], defaultdict(list)
    entries = occupancy([order.patient], users, [], first, end, company=order.company, people_projection=True)
    for load in (appointments, therapy_sessions):
        rows = load([order.patient], users, first, end, limit=5001)
        if len(rows) > 5000:
            return None
        entries.extend(rows)
    for row in entries:
        interval = (get_datetime(row.starts_at), get_datetime(row.ends_at))
        if row.get("patient") in patients:
            shared.append(interval)
        else:
            by_person[row.get("assigned_to") or row.get("user_id")].append(interval)
    absences = calendar([(order.company, user) for user in users], first, end)
    for user in users:
        for period in absences.get((order.company, user), ()):
            by_person[user].append((period["start"], period["end"]))
    return {user: shared + by_person[user] for user in users}


def _permitted(order, prescription):
    """Load the reservation ledger once and share the frequency decision across candidates."""
    from functools import lru_cache
    from frappe.utils import getdate
    from rehab.prescription_policy import Ledger
    from rehab.prescription_rules import validate_occurrences

    if not prescription:
        return None
    history = Ledger(order).occurrences()
    anchor, total = getdate(order.start_date), int(order.sessions_planned)
    if len(history) >= total:
        return lambda start, end: False

    @lru_cache(maxsize=1024)
    def allowed(start, end):
        try:
            # No resources are selected at assignment. Equipment is checked at booking.
            validate_occurrences(prescription, [*history, dict(start=start, end=end)], anchor, total)
        except ValueError:
            return False
        return True

    return allowed


def estimates(order, team, users, effective):
    """Batched, permission-filtered workload and private booking checks for eligible staff."""
    import frappe
    from frappe.utils import get_datetime, getdate, now_datetime
    from rehab.booking_console import duration_for_booking
    from rehab.booking_settings import fixed_starts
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
        expires = getdate(order.end_date) if order.end_date else None
        first, end = horizon(effective, now_datetime(), getdate(order.start_date), expires)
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
        fixed = fixed_starts(order, dates, duration)
        conflicts = {}
        permitted = None
        if shifts and tasks is not None and first < end:
            conflicts = _conflicts(order, users, first, end)
            if conflicts is None:
                return {user: unknown.copy() for user in users}
            permitted = _permitted(order, prescription)
        return {
            user: calendar_hint(
                first, end, duration,
                {day for day in dates if day < end.date() and day.weekday() in weekdays
                 and active_member(team, user, day, day)},
                shifts[user] if shifts is not None else None,
                tasks[user] if tasks is not None else None,
                structured=bool(prescription), expires=expires, fixed=fixed,
                conflicts=conflicts.get(user), permitted=permitted,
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
