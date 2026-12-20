"""Authorized projections of archived, reproducible assessment results."""

import json
import frappe
from rehab import assessment_api as tasks, assessment_history_sources as history
from rehab import assessment_report_api as printing, assessment_workbench_api as workstation
from rehab import assessment_progress_rules as rules, charge_access as access
from rehab import (
    doctor_pathway as pathway,
    doctor_workstation as station,
    patient_course_console as course,
)
from rehab import (
    patient_episode_api as episodes,
    patient_outcome_console as outcome,
    physician_chart,
)
from rehab.assessment_rules import digest
from rehab.clinical_v8_reports import marker
from rehab.function_access import business_whitelist
from rehab.patient_episode_rules import LINK, active_key, source_identity, source_digest
from rehab.protocol_api import actor_lock, request_key
from rehab.screening_api import atomic


def _course(task, lock=False):
    identity = source_identity("assessments", task)
    link = frappe.db.get_value(
        LINK,
        {"section": "assessments", "source_name": task.name, "status": "Active"},
        [
            "episode",
            "source_json",
            "active_key",
            "source_digest",
            "match_basis",
            "patient",
            "company",
        ],
        as_dict=True,
        for_update=lock,
    )
    if not link:
        return ""
    if (
        link.patient != task.patient
        or link.company != task.company
        or link.active_key != active_key(identity)
        or source_digest(identity) != link.source_digest
        or source_digest(json.loads(link.source_json)) != link.source_digest
        or link.match_basis != "Matched"
    ):
        access.fail("疗程关联已变化，请重新核对。")
    if not frappe.db.exists(
        "Rehab Patient Episode",
        dict(
            name=link.episode,
            patient=task.patient,
            company=task.company,
            encounter_key=identity["encounter_key"],
            status=["in", ["Active", "Closed"]],
        ),
    ):
        access.fail("评估与疗程范围不符，请重新核对。")
    return link.episode


def _observe(name, patient, company, key, lock, *, authorized=None):
    from frappe.utils import now_datetime
    from rehab.assessment_context import assigned_projection, permits_reassessment
    from rehab.assessment_history_rules import record as verify
    from rehab.protocol_api import checked

    doc = authorized if authorized is not None else tasks._read_task(name, lock)
    if assigned_projection(doc, frappe.session.user) and (
        doc.inpatient_record or doc.patient_encounter
    ):
        # Task access has checked the assignment and linked patient/company. Use
        # only the native date window for validation. Never return visit fields.
        dt = "Inpatient Record" if doc.inpatient_record else "Patient Encounter"
        native = frappe.db.get_value(
            dt,
            doc.inpatient_record or doc.patient_encounter,
            ["name", "docstatus", *history.EPISODE_FIELDS[dt]],
            as_dict=True,
        )
        if not native:
            return None
        native.doctype = dt
    else:
        native = history.episode(doc)
    record, snapshot = checked(
        verify, doc, native, now_datetime(), verify_reassessment=permits_reassessment
    )
    if (
        not native
        or doc.patient != patient
        or doc.company != company
        or marker(name, lock)["status"] != "Current"
    ):
        return None
    visit = ("ip:" if doc.inpatient_record else "pe:") + native.name
    if key and key != visit:
        tasks._deny()
    physician_chart.check_link(doc, native)
    return rules.observation(record, snapshot, doc.assessment_template, visit, _course(doc, lock))


def _groups(patient, company, key="", episode="", lock=False):
    filters = dict(patient=patient, company=company, status="Completed", docstatus=1)
    if key:
        filters["patient_encounter" if key.startswith("pe:") else "inpatient_record"] = key[3:]
    if episode:
        outcome.course(patient, key, episode)
        linked = episodes.selected_sources(episode, patient, key)["sources"]["assessments"]
        if not linked:
            return []
        filters["name"] = ["in", list(linked)]
    names = frappe.get_list(
        tasks.TASK, filters=filters, pluck="name", order_by="name asc", limit_page_length=501
    )
    if len(names) > 500:
        access.fail("评估超过 500 项，请缩小到本次就诊。")
    observed = []
    total = 0
    for name in names:
        item = pathway.visible(lambda: _observe(name, patient, company, key, lock))
        if not item or episode and item["course"] != episode:
            continue
        total += len(json.dumps(item, ensure_ascii=False).encode())
        if total > 8 * 1024 * 1024:
            access.fail("评估明细过多，请按本次就诊或疗程核对。")
        observed.append(item)
    return rules.series(observed)


def _goal_data(doc, key, episode):
    if not episode:
        return []
    outcome.course(doc.patient, key, episode)
    return [
        dict(
            name=g["name"],
            title=g["title"],
            episode=episode,
            baseline=g["baseline"],
            target=g["target"],
            observation=g["baseline_observation"],
            due=str(g.get("due_on") or ""),
            outcome=g.get("outcome"),
            observed=(g.get("evaluation") or {}).get("observation"),
        )
        for g in pathway._records(doc, key, episode, "Goal")
    ]


def _scope(patient, key="", anchor="", episode="", lock=False):
    patient = access.text(patient)
    doc = None
    if anchor:
        if key or episode:
            tasks._deny()
        anchor = access.text(anchor)
        workstation.access(detail=True, own_task=anchor)
        source = tasks._read_task(anchor, lock)
        if source.patient != patient or source.status == "Cancelled":
            tasks._deny()
        company = source.company
    else:
        key = access.text(key, 150)
        doc = course._visit(patient, key)
        station.clinician()
        if not station.identities(doc.company):
            tasks._deny()
        company = doc.company
        if episode:
            episode = access.text(episode)
    history.access()
    groups = _groups(patient, company, key, episode, lock)
    patient_doc = printing.person(patient, mode=None)
    who = patient_doc.patient_name
    stamp_context = [patient, who, company, key, episode, anchor]
    results = dict(
        patient=patient,
        patient_name=who,
        company=company,
        groups=groups,
        notice="仅展示有权读取且能核验的归档评估，按就诊、疗程、量表版本及有效作答范围分别比较。",
    )
    if anchor:
        results["anchor"] = anchor
    else:
        results["key"] = key
    if episode:
        results["episode"] = episode
    authorized = {}
    if doc:
        if episode:
            accessible = [episode]
        else:
            accessible = [
                e["name"]
                for e in (pathway.visible(lambda: episodes.list_episodes(patient, key)) or {}).get(
                    "episodes", []
                )
            ]
        for eid in accessible:
            linked_goals = pathway.visible(lambda: _goal_data(doc, key, eid))
            if linked_goals is not None:
                authorized[eid] = linked_goals
    for group in groups:
        linked = group.pop("_course")
        if linked in authorized:
            group["episode"] = linked
        names = {p["name"] for p in group["points"]}
        group["goals"] = [
            g
            for eid, goals in authorized.items()
            if not linked or eid == linked
            for g in goals
            if g["baseline"] in names
        ]
        # Print permission is checked separately for every source and goal.
        group["printable"] = all(printing.options(n)["can_print"] for n in names) and all(
            frappe.has_permission(
                pathway.store.RECORD, "print", doc=frappe.get_doc(pathway.store.RECORD, g["name"])
            )
            for g in group["goals"]
        )
        group["stamp"] = digest([stamp_context, group])
        group.pop("_sources")
    return results


@business_whitelist(methods=["GET"])
def view(patient, key="", anchor="", episode=""):
    return access.no_store(_scope(patient, key, anchor, episode))


@business_whitelist(methods=["POST"])
@atomic
def prepare(data):
    from rehab import intake_hub

    p = access.payload(data, {"patient", "key", "anchor", "episode", "id", "stamp", "request_id"})
    actor_lock()
    result = _scope(
        p.get("patient"), p.get("key", ""), p.get("anchor", ""), p.get("episode", ""), True
    )
    group = next((r for r in result["groups"] if r["id"] == p.get("id")), None)
    if not group or not group["printable"]:
        tasks._deny("请核对评估、患者、就诊及关联目标的打印权限。")
    if group["stamp"] != p.get("stamp"):
        access.fail("报告内容或权限已变化，请重新载入并核对。")
    event = "assessment_progress_print"
    intake_hub.append(
        event,
        group["id"],
        request_key(event, p.get("request_id")),
        dict(
            stamp=group["stamp"],
            tasks=[r["name"] for r in group["points"]],
            goals=[g["name"] for g in group["goals"]],
        ),
        person=result["patient"],
        encounter=group["visit"],
    )
    result["groups"] = [group]
    return access.no_store(result)


def references(doc, name=None, lock=False):
    history.access()
    key = ("ip:" if doc.doctype == "Inpatient Record" else "pe:") + doc.name
    groups = _groups(doc.patient, doc.company, key, lock=lock)
    result = []
    for g in groups:
        last = g["points"][-1]
        if name is not None and name != last["name"]:
            continue
        item = dict(
            name=last["name"], kind="progress", title="疗效分析 · " + g["title"], body=g["summary"]
        )
        value = dict(**item, stamp=digest([item, g["id"], g["_sources"]]))
        if name is not None:
            return value
        result.append(value)
    if name is not None:
        physician_chart.deny()
    return result


def overview_point(name, visit):
    from rehab import doctor_overview

    doc = tasks._read_task(name)
    if (doc.patient, doc.company) != (visit.patient, visit.company):
        tasks._deny()
    if marker(name)["status"] != "Current":
        return None
    key = ("ip:" if visit.doctype == "Inpatient Record" else "pe:") + visit.name

    def verify():
        history.access()
        return _observe(name, visit.patient, visit.company, key, False, authorized=doc)

    # Keep authorized prior visits visible to clinical reference and order entry.
    # Only verified observations of this visit may share a plotted series.
    item = (
        pathway.visible(verify)
        if key in ("ip:" + str(doc.inpatient_record), "pe:" + str(doc.patient_encounter))
        else None
    )
    result = doctor_overview.assessment_point(tasks._public_task(doc))
    if item and result.get("series_key"):
        result["series_key"] = item["token"]
        result["direction"] = item["direction"]
    else:
        result.pop("series_key", None)
    return result
