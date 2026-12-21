"""Read-only episode timeline and adjacent treatment plan revisions for physicians."""

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import (
    case_note_api,
    charge_access as access,
    clinical_v8_store as store,
    doctor_pathway as pathway,
    goal_followup,
    patient_course_console as course,
    patient_episode_api as episodes,
    plan_execution,
    plan_progress,
)
from rehab.function_access import business_whitelist
from rehab.protocol_api import version


def _scope(patient, key, episode):
    if not episode or not isinstance(episode, str):
        store.deny()
    visit = course._visit(patient, key)
    store.context(patient, key, episode)
    return visit


@business_whitelist(methods=["GET"])
def compare(patient, key, episode, name, modified):
    visit = _scope(patient, key, episode)
    current = pathway._record(visit, key, episode, name, "Plan")
    after = pathway._outline(current)
    if not after or not current.previous_record:
        store.deny()
    version(current, modified)
    previous = pathway._record(visit, key, episode, current.previous_record, "Plan")
    if previous.root_record != current.root_record or previous.revision >= current.revision:
        store.deny()
    before = pathway._outline(previous)
    if not before:
        store.deny()
    return access.no_store(
        dict(
            patient=patient,
            key=key,
            episode=episode,
            before=before,
            after=after,
            orders=plan_execution.linked_orders(previous),
            now=str(now_datetime()),
        )
    )


def _event(group, at, action, ref, title, **extra):
    return dict(
        group=group,
        at=str(get_datetime(at)) if at else None,
        action=action,
        ref=ref,
        title=title,
        **extra,
    )


def _clinical(visit, key, episode, reports, events, limited):
    names = frappe.get_all(
        store.RECORD,
        filters=dict(
            company=visit.company,
            patient=visit.patient,
            encounter_key=key,
            patient_episode=episode,
            kind=["in", ["Plan", "Goal"]],
        ),
        fields=["name", "kind"],
        limit_page_length=episodes.MAX + 1,
    )
    if len(names) > episodes.MAX:
        access.fail("本疗程记录过多，请分项查阅。")
    for row in names:
        doc = pathway.visible(lambda: pathway._record(visit, key, episode, row.name, row.kind))
        if not doc:
            continue
        outline = pathway.visible(lambda: pathway._outline(doc))
        if not outline:
            continue
        if row.kind == "Plan":
            if ref := outline["content"].get("assessment"):
                reports.add(ref)
            for event in outline["history"]:
                if event["action"] not in {
                    "Created",
                    "Submitted",
                    "Review Approved",
                    "Review Returned",
                    "Superseded",
                    "Plan Paused",
                    "Plan Resumed",
                    "Plan Completed",
                    "Plan Terminated",
                }:
                    continue
                events.append(
                    _event(
                        "plan",
                        event["at"],
                        event["action"],
                        doc.name,
                        outline["title"],
                        revision=doc.revision,
                        actor=event["actor"],
                    )
                )
            continue
        if outline.get("baseline"):
            reports.add(outline["baseline"])
        events.append(
            _event("goal", doc.creation, "Created", doc.name, outline["title"], actor=doc.author)
        )
        history = pathway.visible(
            lambda: goal_followup.history(visit.patient, key, episode, doc.name)
        )
        if not history or history["restricted"]:
            limited.add("goal")
        for item in (history or {}).get("entries", []):
            reports.add(item["assessment"])
            events.append(
                _event(
                    "goal",
                    item["observed_at"],
                    "Evaluated",
                    doc.name,
                    outline["title"],
                    outcome=item["outcome"],
                    actor=item["actor"],
                    percent=item["percent"],
                    assessment=item["assessment"],
                )
            )


def _treatment(visit, key, course_doc, name, events, limited):
    order = pathway.visible(lambda: plan_progress._order(course_doc, name))
    if not order:
        return
    project = order["order_items"][0]["therapy_type"]
    events.append(
        _event(
            "treatment",
            order["created_at"],
            "Order",
            name,
            project,
            status=order["status"],
            stop=order.get("stop_state"),
            sessions=order["sessions"],
        )
    )
    trace = pathway.visible(lambda: pathway.tracking(visit.patient, key, name)) or {}
    for scope in ("tasks", "sessions", "assignments"):
        if trace.get(scope) is None:
            limited.add(scope)
    for row in trace.get("assignments") or []:
        events.append(
            _event(
                "treatment",
                row["effective"],
                "Assignment",
                row["name"],
                project,
                order=name,
                status=row["action"],
                actor=row.get("therapist"),
            )
        )
    for row in trace.get("tasks") or []:
        events.append(
            _event(
                "treatment",
                row["starts"],
                "Booking",
                row["name"],
                project,
                order=name,
                status=row["status"],
                ends=row["ends"],
            )
        )
    for row in trace.get("sessions") or []:
        events.append(
            _event("treatment", row["starts"], "Session", row["name"], project, order=name)
        )


@business_whitelist(methods=["GET"])
def timeline(patient, key, episode):
    visit = _scope(patient, key, episode)
    selected = episodes.selected_sources(episode, patient, key)
    doc = frappe._dict(selected["episode"])
    sources = selected["sources"]
    events = [_event("course", doc.opened_at, "Opened", doc.name, doc.title, actor=doc.opened_by)]
    if doc.closed_at:
        events.append(
            _event("course", doc.closed_at, "Closed", doc.name, doc.title, actor=doc.closed_by)
        )
    limited = set()
    reports = set(sources["assessments"])
    _clinical(visit, key, episode, reports, events, limited)
    for name in reports:
        task = pathway.visible(lambda: pathway._task(name, visit))
        if task and task["status"] == "Completed" and task.get("assessed_at"):
            events.append(
                _event(
                    "assessment",
                    task["assessed_at"],
                    task["stage"],
                    name,
                    task.get("template_name_snapshot") or task.get("assessment_template") or name,
                    score=task.get("total_score"),
                )
            )
    for name in sources["orders"]:
        _treatment(visit, key, doc, name, events, limited)
    for name in sources["cases"]:
        note = pathway.visible(lambda: case_note_api.get_note(name))
        if (
            note
            and note["encounter_key"] == key
            and note["kind"] == "Summary"
            and note["status"] == "Archived"
        ):
            events.append(
                _event(
                    "course",
                    note["completed_at"],
                    "Summary",
                    name,
                    note["payload"]["title"],
                    actor=note["author"],
                )
            )
    for name in sources["followups"]:
        source = pathway.visible(lambda: episodes.source("followups", name))
        if source and key == "ip:" + str(source[0].inpatient_record):
            events.append(_event("course", source[0].creation, "Followup", name, "出院随访计划"))
    events.sort(key=lambda e: (e["at"] or "", e["ref"], e["action"]), reverse=True)
    return access.no_store(
        dict(
            patient=patient,
            key=key,
            episode=episode,
            now=str(now_datetime()),
            events=events,
            limited=sorted(limited),
        )
    )
