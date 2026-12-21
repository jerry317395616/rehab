"""Closed outpatient courses, exclusively for the encounter's attending physician."""

import json
from datetime import timedelta

import frappe
from frappe.utils import get_datetime, get_system_timezone, now_datetime

from rehab import (
    charge_access as access,
    doctor_workstation as doctors,
    followup_rules,
    followup_visit,
    patient_episode_api as episodes,
    patient_visit_console as visits,
)
from rehab.assessment_rules import digest
from rehab.followup_api import rule
from rehab.function_access import business_whitelist
from rehab.outpatient_followup_rules import transition
from rehab.protocol_api import actor_lock, request_key
from rehab.protocol_permissions import fields_allowed
from rehab.rehab.doctype.rehab_outpatient_followup.rehab_outpatient_followup import persist
from rehab.screening_api import atomic

DT = "Rehab Outpatient Followup"


def no_permission(*args, **kwargs):
    return False


def no_query(user=None):
    return "1=0"


def no_share(doc, method=None):
    if doc.get("share_doctype") == DT:
        episodes.deny()


def _source(patient, encounter, episode, lock=False):
    doctors.clinician()
    if not isinstance(encounter, str) or not encounter.startswith("pe:") or not fields_allowed(
        visits.PE, {"practitioner", "status", "encounter_date", "encounter_time"}
    ):
        episodes.deny()
    course, person, _ = episodes.read_episode(episode, lock=lock)
    if (course.patient, course.encounter_key) != (patient, encounter):
        episodes.deny()
    visit = doctors.source(encounter, lock=lock)
    if (
        visit.patient != patient
        or visit.company != course.company
        or visit.docstatus == 2
        or visit.status == "Cancelled"
        or not visits.occurred(visit)
        or visit.practitioner not in {d.name for d in doctors.identities(course.company)}
    ):
        frappe.throw("仅限本次门诊接诊医师办理。", frappe.PermissionError)
    if course.status != "Closed" or not course.closed_at:
        frappe.throw("请先完成本次门诊疗程结案。")
    return course, person


def _plan(course, lock=False):
    name = frappe.db.get_value(DT, {"episode": course.name}, "name", for_update=lock)
    if not name:
        return None
    doc = frappe.get_doc(DT, name, for_update=lock)
    if (doc.physician, doc.patient, doc.company, "pe:" + doc.encounter, doc.episode) != (
        frappe.session.user,
        course.patient,
        course.company,
        course.encounter_key,
        course.name,
    ):
        episodes.deny()
    return doc


def _state(doc, events):
    if not doc:
        return {}
    prior = list(reversed(events))
    draft = next(e for e in prior if e["action"] == "draft")
    activation = next((e["at"] for e in prior if e["action"] == "activate"), None)
    last = next((e["values"]["performed_at"] for e in prior if e["action"] == "contact"), None)
    return dict(
        title=draft["title"],
        purpose=draft["purpose"],
        basis=draft["basis"],
        status=doc.status,
        modified=str(doc.modified),
        activated_at=activation,
        due_on=str(doc.due_on) if doc.due_on else None,
        last_contact=last,
        revisit_on=str(doc.revisit_on) if doc.revisit_on else None,
    )


def _public(course, person, doc):
    events = json.loads(doc.events_json) if doc else []
    state = _state(doc, events)
    masked_phone = None
    if state.get("status") == "Active" and state.get("due_on"):
        for field in ("mobile", "phone"):
            if fields_allowed("Patient", {field}) and field in visits.R.fields() and person.get(field):
                masked_phone = visits.R.masked(person.get(field), field)
                break
    history = [
        {k: v for k, v in e.items() if k not in ("request", "fingerprint", "proof")}
        for e in reversed(events)
    ]
    return access.no_store(
        dict(
            patient=course.patient,
            encounter=course.encounter_key,
            episode=course.name,
            course=course.title,
            physician=frappe.session.user,
            company=course.company,
            patient_name=person.patient_name,
            masked_phone=masked_phone,
            closed_at=str(course.closed_at),
            modified=str(course.modified),
            now=str(now_datetime()),
            timezone=get_system_timezone(),
            plan=state or None,
            history=history,
        )
    )


@business_whitelist(methods=["GET"])
def workspace(patient, encounter, episode):
    course, person = _source(patient, encounter, episode)
    return _public(course, person, _plan(course))


@business_whitelist(methods=["POST"])
@atomic
def change(data):
    payload = access.payload(
        data,
        {"patient", "encounter", "episode", "version", "expected", "request", "action", "fields"},
    )
    actor_lock()
    course, person = _source(
        access.text(payload.get("patient")),
        access.text(payload.get("encounter"), 145),
        access.text(payload.get("episode")),
        lock=True,
    )
    doc = _plan(course, lock=True)
    events = json.loads(doc.events_json) if doc else []
    key = request_key("outpatient-followup", payload.get("request"))
    stamp = digest(payload)
    for item in events:
        if item["request"] == key:
            if stamp != item["fingerprint"]:
                frappe.throw("请勿使用相同请求提交不同资料。")
            return _public(course, person, doc)
    access.version(course, payload.get("version"))
    if doc:
        access.version(doc, payload.get("expected"))
    elif payload.get("expected"):
        episodes.deny()
    state = _state(doc, events)
    now = now_datetime()
    action = access.text(payload.get("action"))
    event = rule(
        transition, state, action, payload.get("fields"), now, get_datetime(course.closed_at)
    )
    if action == "review":
        name = event.pop("encounter")
        event["visit_checked"] = bool(name)
        if name:
            contact = next(e for e in reversed(events) if e.get("values", {}).get("revisit_on"))
            actual = followup_visit.check(
                course.patient,
                course.company,
                name,
                contact["values"]["performed_at"],
                original=course.encounter_key[3:],
                lock=True,
            )
            event["proof"] = digest([course.name, actual])
    event.update(
        sequence=len(events) + 1,
        at=str(now.replace(microsecond=0)),
        request=key,
        fingerprint=stamp,
        actor=frappe.session.user,
    )
    events.append(event)
    if not doc:
        doc = frappe.get_doc(
            dict(
                doctype=DT,
                episode=course.name,
                patient=course.patient,
                encounter=course.encounter_key[3:],
                company=course.company,
                physician=frappe.session.user,
            )
        )
    doc.update(
        dict(
            status=event["status"],
            due_on=event["due_on"],
            revisit_on=event["revisit_on"],
            events_json=followup_rules.canonical(events),
        )
    )
    persist(doc)
    return _public(course, person, doc)


@business_whitelist(methods=["GET"])
def inbox(bucket="due", page=1, summary=0):
    doctors.clinician()
    today = now_datetime().date()
    horizon = str(today + timedelta(days=7))
    day = str(today)
    page = rule(followup_rules.number, page, "页码", 1, 10000)
    if bucket not in (
        "all",
        "due",
        "overdue",
        "today",
        "week",
        "draft",
        "revisit",
        "active",
        "history",
    ):
        frappe.throw("请选择门诊随访范围。")
    counts = dict.fromkeys(
        ("all", "due", "overdue", "today", "week", "draft", "revisit", "active", "history"), 0
    )
    rows = []
    size = 20
    filters = dict(physician=frappe.session.user)
    dates_filter = []
    if str(summary) == "1":
        filters["status"] = "Active"
        dates_filter = [[DT, field, "<=", day] for field in ("due_on", "revisit_on")]
    items = frappe.get_all(
        DT,
        filters=filters,
        or_filters=dates_filter,
        fields=[
            "name",
            "patient",
            "company",
            "encounter",
            "episode",
            "status",
            "due_on",
            "revisit_on",
            "modified",
        ],
        order_by="modified desc,name",
        limit_page_length=0,
    )
    for item in items:
        active = item.status == "Active"
        contact = str(item.due_on) if item.due_on else None
        review = str(item.revisit_on) if item.revisit_on else None
        dates = sorted(filter(None, [contact, review])) if active else []
        tags = {"all", "active" if active else "draft" if item.status == "Draft" else "history"}
        if review and active:
            tags.add("revisit")
        for date in dates:
            if date <= day:
                tags.update(("due", "today" if date == day else "overdue"))
            elif date <= horizon:
                tags.add("week")
        if str(summary) == "1" and "due" not in tags:
            continue
        source = doctors.quiet(
            lambda: _source(item.patient, "pe:" + item.encounter, item.episode), validation=True
        )
        if not source or source[0].company != item.company:
            continue
        for tag in tags:
            counts[tag] += 1
        if bucket in tags and str(summary) != "1":
            rows.append(
                dict(
                    patient=item.patient,
                    patient_name=source[1].patient_name,
                    company=item.company,
                    encounter="pe:" + item.encounter,
                    episode=item.episode,
                    course=source[0].title,
                    status=item.status,
                    due_on=contact,
                    revisit_on=review,
                    next_day=dates[0] if dates else None,
                )
            )
    rows.sort(key=lambda r: r["next_day"] or "9999-12-31")
    return access.no_store(
        dict(
            rows=rows[(page - 1) * size : page * size],
            counts=counts,
            page_size=size,
            total=counts[bucket],
            today=day,
        )
    )
