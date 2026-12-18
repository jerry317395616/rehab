"""Link rehabilitation intake to a native admission without changing ADT records."""

import json
import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import charge_access as A, doctor_workstation as W, patient_visit_console as V
from rehab.assessment_rules import digest
from rehab.function_access import business_whitelist
from rehab.intake_review import optional
from rehab.protocol_api import actor_lock, request_key
from rehab.screening_api import atomic

MODES = ("床旁康复", "治疗区康复", "床旁及治疗区")
EVENT = "patient_visit_ward_accept"


def eligible(doc, doctors):
    return bool(
        doc.status in ("Admitted", "Discharge Scheduled")
        and doc.docstatus != 2
        and doc.primary_practitioner in doctors
        and doc.medical_department
        and doc.admitted_datetime
        and get_datetime(doc.admitted_datetime) <= now_datetime()
        and not doc.discharge_datetime
        and W.doctor_account(frappe.session.user, doc.company)
    )


def receipt(doc, lock=False):
    rows = frappe.db.sql(
        """select actor,creation,extra_json from `tabRehab Patient Operation`
        where encounter_key=%s and patient=%s and action=%s order by creation desc limit 1"""
        + (" for update" if lock else ""),
        ("ip:" + doc.name, doc.patient, EVENT),
        as_dict=True,
    )
    if not rows:
        return None
    row = rows[0]
    fields = {v["field"]: v["after"] for v in json.loads(row.extra_json)["changes"]}
    if (
        fields.get("company") != doc.company
        or fields.get("medical_department") != doc.medical_department
    ):
        return None
    if fields.get("primary_practitioner") != doc.primary_practitioner:
        return None
    return dict(mode=fields["mode"], at=str(row.creation))


@business_whitelist(methods=["POST"])
def board(data):
    V.access()
    p = A.payload(data, ("keyword", "company", "department", "page", "size", "status"))
    if not V.readable(V.IP):
        A.fail("当前岗位没有读取住院记录的权限。", frappe.PermissionError)
    status = p.get("status") or ""
    if status not in ("", "Admitted", "Discharge Scheduled", "Admission Scheduled", "Discharged"):
        A.fail("住院状态无效。")
    rows = V.visit_rows(
        keyword=p.get("keyword") or "",
        company=A.text(p.get("company"), empty=True),
        department=A.text(p.get("department"), empty=True),
        kind="inpatient",
        view="all" if status else "current",
        status=status,
    )
    size = A.integer(p.get("size", 20), 1, 100)
    start = (A.integer(p.get("page", 1), 1, 100000) - 1) * size
    doctors = {r.name for r in W.identities()} if W.S.doctor() else set()
    result = []
    for doc, person, _ in rows[start : start + size]:
        row = V.public(doc, person)
        own = bool(row.get("practitioner") and row["practitioner"] in doctors)
        registered = receipt(doc) if own else None
        row.update(
            accepted=registered, can_receive=own and not registered and eligible(doc, doctors)
        )
        if own:
            from rehab.patient_episode_api import list_episodes

            view = optional(lambda: list_episodes(doc.patient, row["key"]))
            if view is not None:
                row["active_course"] = next(
                    (e["title"] for e in view["episodes"] if e["status"] == "Active"), ""
                )
        result.append(row)
    return A.no_store(dict(rows=result, total=len(rows), modes=list(MODES)))


@business_whitelist(methods=["POST"])
@atomic
def receive(data):
    W.clinician()
    p = A.payload(data, ("patient", "key", "modified", "request_id", "mode", "reason"))
    if V.ref(p.get("key"))[0] != V.IP or p.get("mode") not in MODES:
        A.fail("请选择在院患者和康复方式。")
    actor_lock()
    request_key("ward-intake", p.get("request_id"))
    replay = V.replay(p)
    if replay:
        return replay
    doc = V.checked(p["key"], lock=True)
    A.version(doc, p.get("modified"))
    doctors = {r.name for r in W.identities(doc.company)}
    if (
        doc.patient != p.get("patient")
        or not eligible(doc, doctors)
        or "primary_practitioner" not in A.fields(V.IP, ("primary_practitioner",))
    ):
        A.fail("只有当前主管医生可接收本人的在院记录。", frappe.PermissionError)
    W.source(p["key"], active=True)
    if receipt(doc, True):
        A.fail("本次住院已接收，请刷新。")
    values = dict(
        company=doc.company,
        medical_department=doc.medical_department,
        primary_practitioner=doc.primary_practitioner,
        mode=p["mode"],
    )
    V.record(
        doc,
        p["request_id"],
        "ward_accept",
        digest(p),
        V.plain(p.get("reason"), 500),
        [dict(field=k, before="", after=v, label=V.LABELS.get(k, k)) for k, v in values.items()],
    )
    return A.no_store(dict(key=p["key"], replayed=False))
