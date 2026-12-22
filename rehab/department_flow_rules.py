"""Daily cohorts of verified workflow records. No identifiers leave this module."""

from datetime import date, timedelta

# Each verified source belongs to one bucket per stage, including neutral states.
BUCKETS = {
    "outpatient": ("linked", "unlinked"),
    "inpatient": ("linked", "unlinked"),
    "chart": ("completed", "missing"),
    "baseline": ("assessed", "missing"),
    "planning": ("planned", "noGoal", "noPlan"),
    "orders": ("assigned", "unassigned", "returned", "unbooked", "review", "other"),
    "arrival": ("arrived", "missing", "waiting"),
    "booking": ("completed", "overdue", "missed", "upcoming", "cancelled"),
    "execution": ("submitted", "pending"),
    "billing": ("settled", "pending", "draft", "unpaid", "partial", "adjustment"),
    "review": ("matched", "overdue", "today"),
    "closure": ("closed", "overdue", "today"),
    "outcome": ("documented", "noFinal", "noSummary", "neither"),
    "outpatientContact": ("contacted", "overdue", "failed", "today"),
    "inpatientContact": ("contacted", "overdue", "failed", "today"),
}


def series(key, start, end, rows):
    """Require unique source keys for each cohort; do not truncate a bad row."""
    first = date.fromisoformat(start)
    length = (date.fromisoformat(end) - first).days + 1
    if length not in (7, 14, 30):
        raise ValueError("unexpected window")
    dates = [str(first + timedelta(days=i)) for i in range(length)]
    values = {day: dict.fromkeys(BUCKETS[key], 0) for day in dates}
    seen = set()
    for identity, day, state in rows:
        if not identity or identity in seen or day not in values or state not in values[day]:
            raise ValueError("unverified workflow source")
        seen.add(identity)
        values[day][state] += 1
    return [dict(date=day, counts=values[day]) for day in dates]


def assignment(row):
    flags = set(row["flags"])
    if row["stop"] == "Stopped":
        return "other"
    if flags.intersection({"confirmation", "inconsistent", "invalid", "rejected", "review"}):
        return "review"
    if "returned" in flags:
        return "returned"
    if flags.intersection({"expired", "scheduled_stop"}) or row["status"] != "Authorized":
        return "other"
    if "unassigned" in flags:
        return "unassigned"
    if "unbooked" in flags:
        return "unbooked"
    return "assigned"


def appointment(status, ends_at, now):
    if status in ("Accepted", "Scheduled"):
        return "overdue" if ends_at < now else "upcoming"
    return {"Completed": "completed", "Not Completed": "missed", "Cancelled": "cancelled"}[status]


def documentation(final, summary):
    if final:
        return "documented" if summary else "noSummary"
    return "noFinal" if summary else "neither"


def contacts(nodes, start, end):
    for index, (due, state) in enumerate(nodes, 1):
        if not start <= due <= end:
            continue
        status = {
            "Completed": "contacted",
            "Pending": "today" if due == end else "overdue",
            "Not Completed": "failed",
        }[state]
        yield index, due, status
