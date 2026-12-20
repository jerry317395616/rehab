"""Goal evaluation projections always recheck the evidence against the active user."""

import json

import frappe

from rehab import charge_access as access, clinical_v8_store as store, doctor_pathway as pathway
from rehab import patient_course_console as course, goal_metrics
from rehab.function_access import business_whitelist


def _entry(doc, content):
    evaluation = content.get("evaluation")
    evidence = (evaluation or {}).get("evidence")
    if not evidence or evidence.get("doctype") != "Rehab Assessment Task":
        return None
    checked = store.evidence(evidence, doc.patient, doc.encounter_key)
    if checked["digest"] != evidence.get("digest"):
        return None
    data = {
        k: evaluation.get(k)
        for k in (
            "outcome",
            "observation",
            "observed_at",
            "recommendations",
            "reason",
            "actor",
            "actual",
        )
    }
    data["assessment"] = checked["name"]
    data["percent"] = (
        goal_metrics.progress(content.get("metric"), evaluation.get("actual"))
        if content.get("metric")
        else None
    )
    return data


def project(doc, content):
    result = {"metric": content.get("metric")}
    if content.get("evaluation"):
        entry = pathway.visible(lambda: _entry(doc, content))
        if entry:
            result.update(evaluation=entry, outcome=entry["outcome"])
        else:
            result["evaluation_restricted"] = True
    return result


@business_whitelist(methods=["GET"])
def history(patient, key, episode, name):
    visit = course._visit(patient, key)
    store.context(patient, key, episode)
    doc = pathway._record(visit, key, episode, name, "Goal")
    rows = frappe.get_all(
        store.EVENT,
        filters={"record": doc.name, "action": "Goal Evaluated"},
        fields=["name", "creation", "snapshot_json"],
        order_by="creation desc,name desc",
        limit_page_length=0,
    )
    entries = []
    restricted = False
    for row in rows:
        snapshot = json.loads(row.snapshot_json)
        if snapshot.get("name") != doc.name:
            restricted = True
            continue
        entry = pathway.visible(lambda: _entry(doc, snapshot.get("content") or {}))
        if entry:
            entries.append(dict(entry, id=row.name, recorded=str(row.creation)))
        else:
            restricted = True
    return access.no_store(
        dict(
            patient=patient,
            key=key,
            episode=episode,
            name=name,
            entries=entries,
            restricted=restricted,
        )
    )
