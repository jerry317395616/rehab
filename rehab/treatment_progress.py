"""Read-only queue projections for the tasks already visible to the operator."""

from collections import Counter
from datetime import datetime

from rehab.treatment_v9_scheduling_rules import arrival_transition

TABS = ("Arrival", "Claim", "Ready", "Running", "Review", "Completed", "Exception")
ARRIVED = {"Waiting", "Called", "Present", "Arrived"}
CHECKIN = ("checkin_call", "checkin_present", "checkin_miss", "checkin_requeue")


def queue_actions(status):
    actions = []
    for action in CHECKIN:
        try:
            arrival_transition(status, action)
        except ValueError:
            continue
        actions.append(action)
    return actions


def phase(task, arrived):
    status = task["status"]
    execution = (task.get("actual_execution") or {}).get("status")
    if status == "Completed":
        return "Completed"
    if status in {"Not Completed", "Cancelled"} or execution == "Interrupted":
        return "Exception"
    if execution == "Running":
        return "Running"
    if execution == "Ended":
        return "Review"
    if task.get("care_setting") != "Bedside" and arrived not in ARRIVED:
        return "Arrival"
    return "Claim" if status == "Scheduled" else "Ready"


def progress(row, state, now):
    status = (state or {}).get("status")
    stage = phase(row, status)
    run = row.get("actual_execution") or {}
    ended = datetime.fromisoformat(str(row["ends_at"])) <= now
    flag = ""
    if stage == "Exception":
        flag = (
            "中断交接"
            if run.get("status") == "Interrupted"
            else ("已取消" if row["status"] == "Cancelled" else "未完成")
        )
    elif stage == "Review":
        flag = "已结束，待提交记录"
    elif stage != "Completed":
        if status in {"Unknown", "Stale", "Missed", "Cancelled"}:
            flag = (state or {}).get("label") or "到诊待核对"
        elif ended:
            flag = "已超预约结束时间" if stage == "Running" else "已过预约时段"
        elif (row.get("execution") or {}).get("order_ready") is False:
            flag = "医嘱待核对"
    return dict(
        phase=stage,
        flag=flag,
        attention=bool(flag and flag != "已取消"),
        actual_start=run.get("actual_start"),
        actual_end=run.get("actual_end"),
    )


def page(rows, tab, current, size):
    counts = Counter(row["phase"] for row in rows)
    totals = {stage: counts[stage] for stage in TABS}
    totals["Attention"] = sum(row["attention"] for row in rows)
    totals["all"] = len(rows)
    if tab == "Attention":
        rows = [row for row in rows if row["attention"]]
    elif tab:
        rows = [row for row in rows if row["phase"] == tab]
    offset = (current - 1) * size
    return dict(data=rows[offset : offset + size], total=len(rows), counts=totals, success=True)
