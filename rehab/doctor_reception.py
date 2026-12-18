"""Encounter-first physician queue and explicit, append-only reception starts."""

from datetime import date

import frappe
from frappe.utils import getdate

from rehab import charge_access as A
from rehab import doctor_workstation as W
from rehab import patient_visit_console as V
from rehab.assessment_rules import digest
from rehab.outpatient_checks import visit_state
from rehab.function_access import business_whitelist
from rehab.screening_api import atomic

from rehab import outpatient_queue as queue_flow, waiting_rules

START = "patient_visit_start"

OUTPATIENT = ("called", "waiting", "registered", "active", "missed", "absent", "completed", "withdrawn", "cancelled", "other")
INPATIENT = ("Admitted", "Discharge Scheduled", "Discharged", "Cancelled", "other")


def _starts(visits):
    """Only project timestamps for the already authorised encounter and patient pairs."""
    pairs = {(doc.name, doc.patient) for doc, _, _ in visits}
    if not pairs:
        return {}
    return {
        r.target: str(r.creation)
        for r in frappe.get_all(
            V.R.OP,
            fields=["target", "patient", "creation"],
            filters={"action": START, "target": ["in", [name for name, _ in pairs]]},
            limit_page_length=0,
        )
        if (r.target, r.patient) in pairs
    }


def _clinical_work(visits, started):
    # Older encounters and visits opened through a handoff can already have work.
    # Never manufacture a start time or expose the clinical contents.
    names = [d.name for d, _, _ in visits if not d.docstatus and d.name not in started]
    if not names:
        return set()
    keys = ["pe:" + name for name in names]
    active = set()
    for dt in ("Rehab Order", "Rehab Assessment Task"):
        if A.can(dt, "read") and A.fields(dt, ("patient_encounter",)):
            rows = A.query(
                dt,
                fields=["patient_encounter"],
                filters={"patient_encounter": ["in", names], "docstatus": ["!=", 2]},
                limit=None,
            )
            active.update(r.patient_encounter for r in rows)
    for dt in ("Rehab Physician Note", W.S.RECORD):
        # Own work only, linked to a permitted visit. These private documents
        # are intentionally inaccessible through the generic Desk list.
        rows = frappe.get_all(
            dt,
            fields=["encounter_key"],
            filters={
                "encounter_key": ["in", keys],
                "author": frappe.session.user,
            },
            limit_page_length=0,
        )
        active.update(r.encounter_key[3:] for r in rows)
    return active


def reception_states(visits, info=None):
    """Project workflow state only after applying the caller's visit permissions."""
    outpatient = [row for row in visits if row[0].doctype == V.PE]
    starts = _starts(outpatient)
    work = _clinical_work(outpatient, starts) if outpatient else set()
    if info is None:
        info = queue_flow.events(outpatient)
    return {
        doc.name: waiting_rules.state(visit_state(doc.docstatus, doc.status, doc.name in starts, doc.name in work),
                                      info.get(doc.name, {}).get("event"), queue_flow.strict())
        for doc, _, _ in outpatient
    }, starts


def _eligible(doc, practitioners):
    return bool(
        doc.doctype == V.PE
        and doc.practitioner in practitioners
        and doc.status in (None, "", "Open", "Ordered")
        and not doc.docstatus
        and V.occurred(doc)
        and V.clinical_actor(doc)
        and W.doctor_account(frappe.session.user, doc.company)
    )


def _row(doc, person, state, started, practitioners, fields, doctors):
    outpatient = doc.doctype == V.PE
    doctor = doc.practitioner if outpatient else doc.primary_practitioner
    if ("practitioner" if outpatient else "primary_practitioner") not in fields:
        doctor = None
    if doctor not in doctors:
        doctors[doctor] = V.practitioner_name(doctor)
    patient = V.R.public(person)

    def value(field):
        return str(doc.get(field) or "") if field in fields else ""

    action = "view"
    if state in ("waiting", "called", "active") and _eligible(doc, practitioners):
        action = "continue" if state == "active" else "start"
    elif state in ("Admitted", "Discharge Scheduled") and doctor in practitioners:
        action = "enter"
    return dict(
        key=("pe:" if outpatient else "ip:") + doc.name,
        name=doc.name,
        modified=str(doc.modified),
        company=doc.company,
        department=doc.medical_department,
        practitioner_name=doctors[doctor],
        patient=doc.patient,
        patient_name=patient["patient_name"],
        age=patient.get("age"),
        sex=frappe._(patient["sex"]) if patient.get("sex") else None,
        registered=str(doc.creation) if outpatient else value("admitted_datetime"),
        date=value("encounter_date") if outpatient else value("admitted_datetime"),
        time=value("encounter_time") if outpatient else "",
        reason=value("rehab_visit_reason")[:160] if outpatient else "",
        visit_type=value("rehab_visit_type") if outpatient else "",
        discharge=value("discharge_datetime") if not outpatient else "",
        state=state,
        native_status=doc.status,
        action=action,
        started=started.get(doc.name),
        future=bool(
            outpatient
            and state == "waiting"
            and "encounter_time" in fields
            and "encounter_date" in fields
            and not V.occurred(doc)
        ),
    )


@business_whitelist(methods=["POST"])
def queue(data):
    W.access()
    data = A.payload(data, ("kind", "scope", "view", "date", "keyword", "state", "page", "size"))
    kind, scope = data.get("kind", "outpatient"), data.get("scope", "mine")
    outpatient = kind == "outpatient"
    states = OUTPATIENT if outpatient else INPATIENT
    state = data.get("state", "")
    view = data.get("view", "day" if outpatient else "current")
    if kind not in ("outpatient", "inpatient") or scope not in ("mine", "authorized"):
        A.fail("请选择有效的就诊类型和接诊范围。")
    if view not in (("day", "current", "history") if outpatient else ("current", "history")):
        A.fail("请选择有效的就诊时间范围。")
    if not isinstance(state, str) or (state and state not in states):
        A.fail("请选择有效的接诊状态。")
    size, page = A.integer(data.get("size", 20)), A.integer(data.get("page", 1), 1, 100000)
    today = str(getdate())
    filters = {}
    if view == "day":
        selected = data.get("date") or today
        try:
            if date.fromisoformat(selected).isoformat() != selected:
                raise ValueError
        except TypeError, ValueError:
            A.fail("接诊日期无效。")
        filters.update(date_from=selected, date_to=selected)
    dt = V.PE if outpatient else V.IP
    fields = set(
        A.fields(
            dt,
            (*V.BASE, "primary_practitioner", "admitted_datetime", "discharge_datetime", "status"),
        )
    )
    if not V.readable(dt) or "status" not in fields:
        A.fail("当前账号无权读取该就诊来源。", frappe.PermissionError)
    physicians = {p.name for p in W.identities()} if W.S.doctor() else set()
    visits = W._picker_visits(
        kind, scope, "all" if view == "day" else view, keyword=data.get("keyword", ""), **filters
    )
    flow = queue_flow.events(visits) if outpatient else {}
    projected, starts = reception_states(visits, flow)
    counts = dict.fromkeys(states, 0)
    filtered = []
    for doc, person, order in visits:
        status = projected[doc.name] if outpatient else (doc.status if doc.status in INPATIENT else "other")
        if outpatient and view == "current" and status not in ("registered", "waiting", "called", "active", "missed", "absent"):
            continue
        counts[status] += 1
        if not state or status == state:
            filtered.append((doc, person, order, status))
    if outpatient and view != "history":
        filtered.sort(key=lambda item: queue_flow.order(item[0], item[3], flow.get(item[0].name, {}), item[2]))
    offset = (page - 1) * size
    doctors = {}
    rows = [
        _row(d, p, status, starts, physicians, fields, doctors)
        for d, p, _, status in filtered[offset : offset + size]
    ]
    if outpatient:
        for row, (doc, _, _, phase) in zip(rows, filtered[offset:offset + size]):
            row["flow"] = flow.get(doc.name, {})
            row["actions"] = queue_flow.available(doc, phase, row["flow"])
    return A.no_store(
        dict(
            rows=rows,
            total=len(filtered),
            counts=counts,
            all=sum(counts.values()),
            today=today,
            updated=str(V.now_datetime()),
        )
    )


@business_whitelist(methods=["POST"])
@atomic
def start(data):
    """Lock the native source and deduplicate concurrent starts across browser sessions."""
    W.clinician()
    data = A.payload(data, ("key", "patient", "modified"))
    key = A.text(data.get("key"), 145)
    if V.ref(key)[0] != V.PE:
        A.fail("仅门诊支持开始接诊。")
    doc = V.checked(key, "write", lock=True)
    if doc.patient != data.get("patient") or not _eligible(
        doc, {p.name for p in W.identities(doc.company)}
    ):
        A.fail("仅本次已到接诊时间的门诊接诊医师本人可以开始接诊。", frappe.PermissionError)
    A.version(doc, data.get("modified"))
    queue_flow.check_care(doc, True)
    W.source(key, active=True)
    existing = frappe.db.sql(
        """select name from `tabRehab Patient Operation`
           where target=%s and patient=%s and action=%s limit 1 for update""",
        (doc.name, doc.patient, START),
    )
    if not existing:
        intent = dict(
            key=key, patient=doc.patient, practitioner=doc.practitioner, company=doc.company
        )
        V.record(
            doc,
            "start-" + digest([key, doc.patient]),
            "start",
            digest(intent),
            "开始门诊接诊",
            [dict(field="practitioner", label="接诊医师", before="", after=doc.practitioner)],
        )
    return W.get_context(key)
