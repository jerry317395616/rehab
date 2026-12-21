"""Derive read-only order follow-up signals from already scoped dispatch records."""

from collections import defaultdict
from datetime import timedelta


# Display order, not a clinical severity scale. A single order can have several signals.
SIGNALS = (
    "confirmation",
    "inconsistent",
    "invalid",
    "returned",
    "rejected",
    "expired",
    "overlap",
    "review",
    "expiring",
    "unassigned",
    "unbooked",
    "scheduled_stop",
)


def board(records, start, today, analytics=False):
    """Use the order validity dates for cohort membership, current state for all signals."""
    groups = defaultdict(list)
    rows = []
    for item in records:
        first, last = item["start"], item["end"]
        if first > today or (last and last < start and last >= first):
            continue
        progress = item["progress"]
        flags = []
        row = dict(
            name=item["name"],
            department=item["department"],
            project=item["project"],
            start=str(first),
            end=str(last) if last else None,
            status=item["status"],
            dispatch=item["dispatch"],
            stop=item["stop"],
            planned=item["planned"],
            completed=progress["completed"] if progress else None,
            reserved=progress["reserved"] if progress else None,
            remaining=progress["remaining"] if progress else None,
            flags=flags,
        )
        rows.append(row)
        if item["stop"] == "Stopped":
            continue
        if (
            not last
            or first > last
            or not item["visit"]
            or not item["frequency"]
            or item["planned"] < 1
        ):
            flags.append("invalid")
        if item["confirmation_error"]:
            flags.append("confirmation")
        if not progress or progress["used"] > item["planned"]:
            flags.append("inconsistent")
        if progress and progress["completed"] >= item["planned"]:
            continue
        if item["status"] == "Rejected":
            flags.append("rejected")
            continue
        if item["stop"] == "Scheduled":
            flags.append("scheduled_stop")
            continue
        if last and first <= last < today:
            flags.append("expired")
            continue
        if item["dispatch"] == "returned":
            flags.append("returned")
        if item["status"] != "Authorized":
            flags.append("review")
        if "invalid" in flags or "confirmation" in flags or "inconsistent" in flags:
            continue
        if item["status"] == "Authorized":
            groups[(item["patient"], item["visit"], item["project"])].append(row)
        if not progress["remaining"]:
            continue
        if last <= today + timedelta(days=3):
            flags.append("expiring")
        if item["status"] == "Authorized":
            if item["dispatch"] == "pending":
                flags.append("unassigned")
            elif item["dispatch"] == "assigned" and not progress["reserved"]:
                flags.append("unbooked")

    # All candidates start on/before today and end on/after today, so they share today.
    for group in groups.values():
        if len(group) > 1:
            for row in group:
                row["flags"].append("overlap")
    for row in rows:
        row["flags"].sort(key=SIGNALS.index)
    rows.sort(
        key=lambda r: (
            SIGNALS.index(r["flags"][0]) if r["flags"] else len(SIGNALS),
            r["end"] or "",
            r["name"],
        )
    )
    return dict(rows=rows, analysis=_analysis(rows, start, today) if analytics else None)


def _analysis(rows, start, today):
    dates = [str(start + timedelta(days=i)) for i in range((today - start).days + 1)]
    trend = {day: dict(date=day, total=0, flagged=0) for day in dates}
    projects = {}
    carry = 0
    for r in rows:
        name = r["project"]
        project = projects.setdefault(name, dict(project=name, total=0, flagged=0))
        project["total"] += 1
        project["flagged"] += bool(r["flags"])
        if r["start"] in trend:
            trend[r["start"]]["total"] += 1
            trend[r["start"]]["flagged"] += bool(r["flags"])
        else:
            carry += 1
    return dict(
        carry=carry,
        trend=list(trend.values()),
        projects=sorted(
            projects.values(), key=lambda p: (-p["flagged"], -p["total"], p["project"])
        ),
    )
