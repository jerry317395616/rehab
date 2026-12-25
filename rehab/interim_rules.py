"""Course-bound checkpoints and comparisons for the physician's interim review."""

from datetime import date


def in_window(at, course, now):
    stamp = str(at or "").replace("T", " ")
    day = stamp[:10]
    try:
        date.fromisoformat(day)
    except ValueError:
        return False
    return (
        stamp <= str(now)
        and (not course.get("starts_on") or str(course.get("starts_on"))[:10] <= day)
        and (not course.get("ends_on") or day <= str(course.get("ends_on"))[:10])
    )


def link_candidate(report, courses, linked, now):
    """Suggest only an unambiguous course. Caller verifies visit and source visibility."""
    if not report.get("name") or report["name"] in linked:
        return None
    active = [row for row in courses if row.get("status") == "Active"]
    if len(active) != 1:
        return None
    row = active[0]
    if not row.get("starts_on") or not row.get("ends_on"):
        return None
    if report.get("stage") not in ("Initial", "Interim", "Final"):
        return None
    if report.get("status") == "Completed":
        if in_window(report.get("assessed_at"), row, now):
            return row["name"]
    elif (
        report.get("status") in ("Assigned", "In Progress")
        and report["stage"] in ("Interim", "Final")
        and row.get("encounter_key", "").startswith("pe:")
        and in_window(report.get("due_date"), row, str(row["ends_on"])[:10] + " 23:59:59")
    ):
        return row["name"]
    return None


def continued_review(value, today, body, course):
    """Set an additional reminder without extending the authorized treatment period."""
    limit = min(str(body["ends_on"])[:10], str(course.get("ends_on") or body["ends_on"])[:10])
    start = max(str(body["starts_on"])[:10], str(course.get("starts_on") or body["starts_on"])[:10])
    if not start <= today <= limit:
        raise ValueError("当前不在方案与疗程的有效期内，请核对治疗周期。")
    if value is None or value == "":
        return None
    try:
        if type(value) is not str or date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError:
        raise ValueError("下次复评日格式不正确。") from None
    if not today < value <= limit:
        raise ValueError("下次复评日须晚于今天，且不能超过方案与疗程结束日。")
    return value


def schedule(course, plans, reports, closure, now):
    """Dates match candidate evidence only. A report cannot sign off a plan."""
    if not course or reports is None or closure is None:
        return None
    linked = set(closure["assessments"])
    tasks = [r for r in reports if r["stage"] == "Interim" and r["name"] in linked]
    results = sorted(
        (
            (str(r["assessed_at"]), r["name"])
            for r in tasks
            if r["status"] == "Completed" and in_window(r.get("assessed_at"), course, now)
        ),
        reverse=True,
    )
    pending = [r["name"] for r in tasks if r["status"] in ("Assigned", "In Progress")]
    nodes = []
    today = date.fromisoformat(str(now)[:10])
    for plan in plans:
        if course["status"] != "Active" or plan["status"] != "Effective":
            continue
        body = plan["content"]
        by_date = {}
        for i, item in enumerate([body, *body["items"]]):
            if not item.get("review_on"):
                continue
            day = str(item["review_on"])[:10]
            try:
                remaining = (date.fromisoformat(day) - today).days
            except ValueError:
                continue
            if day not in by_date:
                by_date[day] = dict(plan=plan["name"], day=day, remaining=remaining, lines=[])
            # Zero denotes the plan itself. Item numbers start at one.
            by_date[day]["lines"].append(i)
        # Keep signed dates. Only the latest visible continuation can add a reminder.
        continuation = next(
            (e for e in plan.get("history", []) if e["action"] == "Interim Continued"), None
        )
        if continuation and continuation.get("assessment") in {name for _, name in results}:
            day = continuation.get("next_review")
            if day:
                delta = (date.fromisoformat(day) - today).days
                extra = by_date.setdefault(day, dict(plan=plan["name"], day=day, remaining=delta, lines=[]))
                extra["continued"] = True
        for node in by_date.values():
            node["candidate"] = next(
                (
                    name
                    for at, name in results
                    if node["day"] <= at[:10] <= str(body["ends_on"])[:10]
                ),
                None,
            )
            nodes.append(node)
    nodes.sort(key=lambda n: (bool(n["candidate"]), n["day"], n["plan"]))
    return dict(nodes=nodes, reports=[r[1] for r in results], pending=pending)


def comparison(groups, name, episode, course, now, *, stage="Interim"):
    """Only compare previous observations in the exact verified scoring series."""
    for group in groups:
        if group["_course"] != episode:
            continue
        before = []
        for point in group["points"]:
            if not in_window(point["at"], course, now):
                continue
            if point["name"] == name and point["stage"] == stage:

                def project(row):
                    if row is None:
                        return None
                    return {k: row[k] for k in ("name", "at", "score")}

                def earlier(stage):
                    return [r for r in before if r["stage"] == stage and r["at"] < point["at"]]

                initial = earlier("Initial")
                prior = earlier("Interim")
                return dict(
                    title=group["title"],
                    fingerprint=group["fingerprint"],
                    direction=group["direction"],
                    current=project(point),
                    baseline=project(initial[-1 if stage == "Final" else 0] if initial else None),
                    previous=project(prior[-1] if prior else None),
                )
            before.append(point)
    return None


def finals(course, reports, closure, now):
    if not course or reports is None or closure is None:
        return None
    linked = set(closure["assessments"])
    rows = sorted(
        (
            (str(r["assessed_at"]), r["name"])
            for r in reports
            if r["stage"] == "Final"
            and r["name"] in linked
            and r["status"] == "Completed"
            and in_window(r.get("assessed_at"), course, now)
        ),
        reverse=True,
    )
    return [name for _, name in rows]
