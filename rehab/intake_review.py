"""Intake projections. Restrict each source independently, including the appointment board."""
import frappe
from frappe.utils import getdate, strip_html

from rehab import charge_access as A
from rehab import patient_visit_console as visits


def optional(read):
    messages = list(frappe.local.message_log or [])
    try:
        return read()
    except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError):
        return None
    finally:
        frappe.local.message_log = messages


def _recent(patient, company):
    if not visits.readable(visits.PE) or "encounter_date" not in A.fields(visits.PE, ("encounter_date",)):
        return None
    rows = visits.visit_rows(patient=patient, company=company, kind="outpatient",
                             view="history", date_to=str(getdate()))
    for doc, person, _ in rows:
        if doc.status == "Cancelled" or doc.docstatus != 1:
            continue
        row = visits.public(doc, person)
        doctor = None
        if row.get("practitioner"):
            candidate = optional(lambda: visits.P.selected(row["practitioner"], company, patient))
            if candidate and candidate.department == doc.medical_department:
                doctor = dict(value=candidate.name, label=candidate.practitioner_name)
        return dict(key=row["key"], date=row["date"], department=row["department"],
                    name=row.get("practitioner_name"), doctor=doctor)
    return {}


def _episode(patient, company):
    from rehab.patient_episode_api import read_episode
    for name in frappe.get_all("Rehab Patient Episode",
                               filters={"patient": patient, "company": company, "status": "Active"},
                               order_by="opened_at desc, name desc", pluck="name", limit_page_length=20):
        entry = optional(lambda: read_episode(name))
        if not entry:
            continue
        doc = entry[0]
        if (doc.patient, doc.company, doc.status) == (patient, company, "Active"):
            return dict(key=doc.encounter_key, title=doc.title, name=doc.name)
    return None


def _booking(patient, company):
    from rehab import booking_console as booking
    booking.planner()
    def today():
        rows = booking.day(company=company, patient=patient)["records"]
        return [str(r["starts_at"])[11:16] for r in rows if r["status"] in booking.S.ACTIVE]

    def pending():
        page = booking._orders(company, "", "", "", False, 1, 1, patient=patient)
        return dict(total=page["total"])

    return dict(times=optional(today), pending=optional(pending))


def advice(patient, company):
    return dict(patient=patient, company=company, recent=optional(lambda: _recent(patient, company)),
                episode=optional(lambda: _episode(patient, company)),
                booking=optional(lambda: _booking(patient, company)))


def allergy(doc):
    # Account must be able to read both the selected encounter and the patient field.
    person = visits.source(doc)
    if "allergies" not in A.fields("Patient", ("allergies",)):
        return dict(state="unavailable")
    value = strip_html(person.get("allergies") or "").strip()
    if not value:
        return dict(state="unknown")
    return dict(state="recorded", text=value, updated=str(person.modified))


def check_sections(doc, html):
    from rehab.medical_template_format import plain_text
    from rehab.outpatient_checks import omissions
    phase = doc.get("rehab_visit_type") if "rehab_visit_type" in A.fields(visits.PE, ("rehab_visit_type",)) else ""
    return dict(phase=phase or "门诊", review=omissions(plain_text(html), phase == "复诊"))


def completion(doc):
    """A visit is not a course closure. Never read another author's private notes."""
    from rehab import physician_chart as charts
    from rehab.assessment_rules import digest

    key = "pe:" + doc.name
    rows = frappe.get_all(
        charts.NOTE,
        filters=dict(encounter_key=key, patient=doc.patient, company=doc.company, author=frappe.session.user),
        fields=charts.FIELDS, order_by="creation desc, revision desc", limit_page_length=0,
    )
    latest = {}
    for row in rows:
        if row.note_key not in latest or latest[row.note_key].revision < row.revision:
            latest[row.note_key] = row
    completed = [r for r in latest.values() if r.status == "Completed"]
    drafts = sum(r.status == "Draft" for r in latest.values())
    phase = doc.get("rehab_visit_type") if "rehab_visit_type" in A.fields(visits.PE, ("rehab_visit_type",)) else ""
    checks = dict(phase=phase or "门诊", drafts=drafts, completed=len(completed), review=[], blocked="")
    if completed:
        last = max(completed, key=lambda r: (r.creation, r.revision))
        body = charts._get(last)
        checks.update(check_sections(doc, body["html"]))
    # Hospitals with an external EMR can confirm the note there. Strict mode applies
    # only to this console and never changes native Healthcare document permissions.
    if frappe.conf.get("rehab_require_outpatient_chart") in (1, "1", True) and (drafts or not completed):
        checks["blocked"] = "院内规则要求先完成本人本次门诊病历，并处理未完成的草稿。"
    checks["ack_required"] = bool(drafts or not completed or checks["review"])
    return checks, digest([checks, sorted((r.name, r.revision, r.status) for r in latest.values())])
