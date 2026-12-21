"""Aggregate only verified inputs. The browser receives counts, never source rows."""

from collections import Counter, defaultdict
from datetime import datetime

from rehab.order_quality_rules import SIGNALS


def orders(rows):
    flags = Counter()
    projects = defaultdict(Counter)
    total = Counter()
    excluded = flagged = 0
    for r in rows:
        flags.update(set(r["flags"]))
        flagged += bool(r["flags"])
        if (
            r["status"] != "Authorized"
            or r["stop"] == "Stopped"
            or set(r["flags"]).intersection(("invalid", "inconsistent", "confirmation"))
            or not r["planned"]
            or r["completed"] is None
            or not 0 <= r["completed"] <= r["planned"]
        ):
            excluded += 1
            continue
        for group in (projects[r["project"]], total):
            group.update(
                planned=r["planned"], completed=r["completed"], reserved=r["reserved"], orders=1
            )

    def stats(counts):
        return {key: counts[key] for key in ("orders", "planned", "completed", "reserved")}

    return dict(
        **stats(total),
        excluded=excluded,
        flagged=flagged,
        signals=[dict(code=k, count=flags[k]) for k in SIGNALS if flags[k]],
        projects=[
            dict(project=k, **stats(v))
            for k, v in sorted(
                projects.items(), key=lambda x: (x[1]["completed"] - x[1]["planned"], x[0])
            )
        ],
    )


def workload(runs, names):
    groups = defaultdict(list)
    seen = set()
    for row in runs:
        if row["name"] in seen or not row.get("actor"):
            raise ValueError("invalid execution")
        seen.add(row["name"])
        seconds = (
            datetime.fromisoformat(row["end"]) - datetime.fromisoformat(row["start"])
        ).total_seconds()
        if seconds < 0:
            raise ValueError("invalid interval")
        groups[row["actor"] if names.get(row["actor"]) else None].append((row, seconds))
    workers = []
    for key, items in groups.items():
        outpatient = sum(r["encounter"].startswith("pe:") for r, _ in items)
        workers.append(
            dict(
                label=names[key] if key else "其他执行（姓名受限）",
                patients=len({r["patient"] for r, _ in items}),
                executions=len(items),
                outpatient=outpatient,
                inpatient=len(items) - outpatient,
                minutes=round(sum(s for _, s in items) / 60, 1),
            )
        )
    return dict(
        executions=len(runs),
        patients=len({r["patient"] for r in runs}),
        minutes=round(sum(s for items in groups.values() for _, s in items) / 60, 1),
        workers=sorted(workers, key=lambda w: (-w["executions"], w["label"])),
    )


def outcomes(reviews):
    counts = Counter()
    by_scale = defaultdict(Counter)
    for result in reviews:
        if not result or not result.get("baseline"):
            counts["unmatched"] += 1
            continue
        direction = result["direction"]
        change = result["current"]["score"] - result["baseline"]["score"]
        if direction not in ("HigherBetter", "HigherWorse"):
            state = "unknown"
        elif not change:
            state = "same"
        elif (change > 0) == (direction == "HigherBetter"):
            state = "improved"
        else:
            state = "declined"
        counts[state] += 1
        by_scale[result["title"], result["fingerprint"]][state] += 1

    def stats(group):
        return {key: group[key] for key in ("improved", "same", "declined", "unknown")}

    return dict(
        **stats(counts),
        unmatched=counts["unmatched"],
        scales=[
            dict(title=title, version=version[:10], **stats(row))
            for (title, version), row in sorted(by_scale.items())
        ],
    )


def outpatient_nodes(events, status, current_due):
    """A retry or deferral moves a contact, not a second failed appointment."""
    due = None
    rows = []
    for item in events:
        kind = item["action"]
        if kind == "contact":
            outcome = item["values"]["outcome"]
            if not due or outcome not in ("Completed", "Declined", "Unable", "NoAnswer"):
                raise ValueError("invalid timeline")
            if outcome != "NoAnswer":
                rows.append((due, "Completed" if outcome == "Completed" else "Not Completed"))
        due = item["due_on"]
    if not events or events[-1]["status"] != status or due != current_due:
        raise ValueError("stale followup")
    if status == "Active" and due:
        rows.append((due, "Pending"))
    return rows


def followups(nodes, start, today):
    counters = Counter()
    for due, state in nodes:
        if state not in ("Completed", "Pending", "Not Completed") or not start <= due <= today:
            continue
        counters[state] += 1
        if state == "Pending" and due < today:
            counters["overdue"] += 1
    return dict(
        completed=counters["Completed"],
        pending=counters["Pending"],
        failed=counters["Not Completed"],
        overdue=counters["overdue"],
    )
