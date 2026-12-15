"""Small read-only projections for the physician's authorised encounter."""

import json
from datetime import datetime, timedelta

from rehab.assessment_rules import digest


def schedule_fields(raw):
    """Never attach a full clinical prescription or risk findings to list rows."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    if not isinstance(raw, dict):
        return {}
    summary = {
        field: raw[field]
        for field in (
            "period_days",
            "period_limit",
            "planned_duration",
            "duration_min",
            "duration_max",
        )
        if type(raw.get(field)) is int and raw[field] > 0
    }
    if raw.get("period_kind") in ("Calendar", "Rolling"):
        summary["period_kind"] = raw["period_kind"]
    risk = raw.get("risk")
    if isinstance(risk, dict) and risk.get("disposition") in ("Precautions", "Do Not Treat"):
        summary["risk_notice"] = risk["disposition"]
    return summary


def assessment_point(task):
    # Input is already field-filtered by assessment_api._public_task.
    keys = (
        "name",
        "assessment_template",
        "stage",
        "status",
        "assessed_at",
        "inpatient_record",
        "patient_encounter",
    )
    result = {key: task.get(key) for key in keys}
    if task.get("status") != "Completed" or task.get("docstatus") != 1:
        return result
    for key in ("template_name_snapshot", "total_score", "scale_min", "scale_max"):
        if task.get(key) is not None:
            result[key] = task[key]
    if (
        task.get("template_digest")
        and task.get("assessment_template")
        and task.get("score_algorithm")
    ):
        result["series_key"] = digest(
            [
                task["assessment_template"],
                task["template_digest"],
                task["score_algorithm"],
                task.get("scale_min"),
                task.get("scale_max"),
                task.get("rule_context"),
            ]
        )
    return result


def execution_stage(bookings, progress):
    if progress["planned"] > 0 and progress["completed"] == progress["planned"]:
        return "Completed"
    states = {r["status"] for r in bookings}
    if "Accepted" in states:
        return "Accepted"
    if "Scheduled" in states:
        return "Scheduled"
    if progress["reserved"]:
        return "Reserved"
    return None


def live_stages(visit, rows, tasks):
    """Refine accepted tasks only with explicitly visible matching execution records."""
    from rehab import charge_access as access
    from rehab.execution_rules import RUN

    targets = {
        t.name: row
        for row in rows
        if row.get("execution_stage") == "Accepted"
        for t in tasks[row["name"]]
        if t.status == "Accepted"
    }
    fields = ["treatment_task", "status", "patient", "company", "rehab_order", "encounter_key"]
    if not targets or not access.can(RUN, "read") or set(access.fields(RUN, fields)) != set(fields):
        return
    runs = access.query(
        RUN, fields=fields, filters={"treatment_task": ["in", list(targets)]}, limit=None
    )
    priority = {"Interrupted": 3, "Running": 2, "Ended": 1}
    key = ("pe:" if visit.doctype == "Patient Encounter" else "ip:") + visit.name
    for run in runs:
        row = targets.get(run.treatment_task)
        if not row or (run.patient, run.company, run.rehab_order, run.encounter_key) != (
            visit.patient,
            visit.company,
            row["name"],
            key,
        ):
            continue
        if priority.get(run.status, 0) > priority.get(row["execution_stage"], 0):
            row["execution_stage"] = run.status


def routing_stages(rows, now):
    """Project only visible dispatch and routing sources. Never assert slot availability."""
    import frappe
    from frappe.utils import get_datetime
    from rehab import assignment_api, charge_access as access, team_dispatch
    from rehab.assignment_rules import selected

    pending = {r["name"]: r for r in rows if r.get("progress") and not r.get("execution_stage")}
    if not pending:
        return
    fields = ["open_order", "status"]
    if not access.can(team_dispatch.ITEM, "read") or set(
        access.fields(team_dispatch.ITEM, fields)
    ) != set(fields):
        return
    filters = {"open_order": ["in", list(pending)]}
    visible = access.query(team_dispatch.ITEM, fields=fields, filters=filters, limit=None)
    for item in visible:
        if item.status in team_dispatch.OPEN:
            row = pending.pop(item.open_order, None)
            if row:
                row["execution_stage"] = "Awaiting Assignment"
    if not pending or not access.can(assignment_api.RULE, "read"):
        return
    # Suppress the next stage if the queue or rule history is only partially visible.
    hidden = team_dispatch.open_statuses(list(pending))
    fields = set(assignment_api.FIELDS) - {"name"}
    if set(access.fields(assignment_api.RULE, fields)) != fields:
        return
    filters = {"rehab_order": ["in", list(pending)]}
    visible = access.query(
        assignment_api.RULE,
        fields=list(assignment_api.FIELDS),
        filters=filters,
        order_by="rehab_order,revision",
        limit=20001,
    )
    if not visible or len(visible) > 20000:
        return
    totals = frappe.get_all(
        assignment_api.RULE,
        filters=filters,
        fields=["rehab_order", {"COUNT": "name", "as": "total"}],
        group_by="rehab_order",
        order_by=None,
        limit_page_length=len(pending),
    )
    counts = {r.rehab_order: r.total for r in totals}
    allowed = {}
    for rule in visible:
        allowed.setdefault(rule.rehab_order, []).append(rule)
    for name, rules in allowed.items():
        if name in hidden or counts.get(name) != len(rules) or len(rules) > 1000:
            continue
        if any(
            r.revision != i + 1
            or (r.previous_rule or None) != (rules[i - 1].name if i else None)
            or assignment_api.fingerprint(r) != r.content_digest
            for i, r in enumerate(rules)
        ):
            continue
        row = pending[name]
        item = row["order_items"][0]
        start = (
            max(now, datetime.fromisoformat(item["start_date"])) if item.get("start_date") else now
        )
        end = (
            datetime.fromisoformat(item["end_date"]) + timedelta(days=1)
            if item.get("end_date")
            else None
        )
        if end and start >= end:
            continue
        times = [
            start,
            *(
                dt
                for r in rules
                if (dt := get_datetime(r.effective_from)) > start and (not end or dt < end)
            ),
        ]
        if any(selected(rules, time) for time in times):
            row["execution_stage"] = "Awaiting Booking"
