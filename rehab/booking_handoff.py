"""Route an order to the right booking queue without reserving a treatment slot."""

from datetime import timedelta

from rehab.assignment_rules import date_time, selected


def windows(history, start, end, *, target=False, duration=None, stop=None):
    """Yield the first possible start per effective revision, using site-local time.

    Assignment is matched at treatment start. The full session must fit that
    calendar day and finish by a scheduled order stop. Resources are checked later.
    """
    if stop:
        end = min(end, stop) if end else stop
    cuts = {start}
    if not target:
        cuts.update(date_time(r["effective_from"]) for r in history)
    seen = set()
    for point in sorted(cuts):
        if point < start or (end and point >= end):
            continue
        rule = selected(history, point)
        if not rule or rule["revision"] in seen:
            continue
        if duration:
            span = timedelta(minutes=duration)
            midnight = point.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            if point + span > midnight:
                if target or selected(history, midnight) != rule:
                    continue
                point = midnight
            if end and point + span > end:
                continue
        seen.add(rule["revision"])
        yield point, rule


def blocker(pending, available):
    if pending == "Returned":
        return "分派已退回，请联系科室负责人在「治疗分派 → 退回待处理」重新办理。"
    if pending:
        return "已交治疗组，等待组长在「治疗分派」指定责任治疗师。"
    if not available:
        return "医嘱有效期内暂无匹配的责任分派，请联系科室负责人核对分派与生效时间。"
    return None


def first_assignment(points, therapist, check):
    """A withdrawn or ineligible earlier assignee must not mask a later valid assignment."""
    rejected = None
    for point, rule in points:
        if therapist and rule["assigned_to"] != therapist:
            continue
        if check and rule.get("therapy_team") and check(rule):
            if rejected is None:
                rejected = (
                    point,
                    rule,
                    "责任分派需要重新核对，请联系科室负责人检查治疗组、人员及项目资质。",
                )
            continue
        return point, rule, None
    return rejected or (None, None, None)


def stage(counts, reason=None):
    if counts["remaining"] is None or (
        counts.get("planned") is not None
        and counts["completed"] + counts["reserved"] > counts["planned"]
    ):
        return "verify"
    if not counts["remaining"]:
        return "reserved" if counts["reserved"] else "completed"
    if reason:
        return "blocked"
    return "followup" if counts["completed"] or counts["reserved"] else "first"


def paginate(rows, group, offset, size, include_blocked):
    totals = dict(first=0, followup=0, blocked=0)
    visible = []
    for row in rows:
        key = row["booking_stage"]
        totals[key] += 1
        if group == "waiting":
            if row.get("wait"):
                visible.append(row)
            continue
        if (group and key != group) or (not group and key == "blocked" and not include_blocked):
            continue
        visible.append(row)
    if group == "waiting":
        visible.sort(key=lambda row: (row["wait"]["date"], row["wait"]["since"], row["name"]))
    return dict(
        data=visible[offset : offset + size], total=len(visible), stage_counts=totals, success=True
    )
