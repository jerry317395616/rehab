"""Physician encounter projection of native assessment, chart and episode workflows."""
import frappe

from rehab import assessment_api, case_note_api as notes, doctor_workstation as doctors
from rehab import document_v10_api as documents, document_v10_store as charts
from rehab import document_v10_documents, document_v10_signing
from rehab import medical_templates, patient_episode_api as courses
from rehab.clinical_v8_reports import marker
from rehab.charge_access import no_store
from rehab.protocol_api import actor_lock
from rehab.screening_api import atomic


def visit(patient, encounter):
    doctors.access()
    doc = doctors.source(encounter)
    if doc.patient != patient:
        courses.deny()
    return doc


def course(patient, encounter, episode, write=False):
    doc = visit(patient, encounter)
    if write:
        doctors.clinician()
        if not doctors.identities(doc.company):
            courses.deny()
        actor_lock()
        frappe.db.sql("select name from tabPatient where name=%s for update nowait", (patient,))
    row, _, _ = courses.read_episode(episode, lock=write)
    if (row.patient, row.encounter_key, row.company) != (patient, encounter, doc.company):
        courses.deny()
    if write and row.status != "Active":
        frappe.throw("该疗程已经结束，请查看已保存的文书。")
    return row


@frappe.whitelist(methods=["GET"])
def episodes(patient, encounter):
    visit(patient, encounter)
    return no_store(courses.list_episodes(patient, encounter)["episodes"])


def assessment_row(name, episode, linked):
    doc, source = courses.source("assessments", name)
    if (source["encounter_key"] != episode.encounter_key or source["patient"] != episode.patient
            or source["company"] != episode.company or not source["context_verified"]
            or doc.status != "Completed" or doc.docstatus != 1):
        return None
    if not linked and frappe.db.exists(courses.LINK, {
        "section": "assessments", "source_name": name, "status": ["in", ["Active", "Pending"]]
    }):
        return None
    from rehab import assessment_progress
    version=doctors.quiet(lambda:assessment_progress._observe(name,doc.patient,doc.company,episode.encounter_key,False),validation=True)
    public = assessment_api._public_task(doc)
    return {"series_key":version["token"] if version else None,**{key: public.get(key) for key in (
        "name", "stage", "template_name_snapshot", "assessment_template", "assessed_at",
        "total_score", "scale_min", "scale_max", "conclusion", "template_digest", "score_algorithm",
    )}, "linked": linked, "validity":marker(doc.name)["status"]}


def assessments(episode, linked):
    key, ref = episode.encounter_key.split(":", 1)
    filters = {
        "patient": episode.patient, "company": episode.company, "docstatus": 1, "status": "Completed",
        "inpatient_record" if key == "ip" else "patient_encounter": ref,
    }
    names = frappe.get_list(assessment_api.TASK, filters=filters, pluck="name",
                            order_by="assessed_at asc, name asc", limit_page_length=courses.MAX + 1)
    if len(names) > courses.MAX:
        frappe.throw("本次就诊评估数量超出对照范围，请核对就诊。")
    result = []
    for name in names:
        row = doctors.quiet(lambda: assessment_row(name, episode, name in linked))
        if row:
            result.append(row)
    return result


@frappe.whitelist(methods=["GET"])
def workspace(patient, encounter, episode):
    row = course(patient, encounter, episode)
    sources = courses.selected_sources(episode, patient, encounter)["sources"]
    summaries = []
    for name in sources["cases"]:
        item = notes.get_note(name)
        if item["kind"] == "Summary":
            summaries.append(item)
    chart_rows = doctors.quiet(lambda: charts.records(
        ["Communication"], dict(patient=patient, encounter=encounter, patient_episode=episode), limit=2000
    ))
    from rehab.patient_course_console import can_continue
    writable = row.status == "Active" and bool(doctors.identities(row.company) and doctors.S.doctor())
    return no_store(dict(
        episode=courses.public(row, courses.PUBLIC_EPISODE), actor=frappe.session.user,
        summaries=sorted(summaries, key=lambda n: n["modified"], reverse=True),
        assessments=doctors.quiet(lambda: assessments(row, set(sources["assessments"]))),
        can_continue=bool(doctors.quiet(lambda: can_continue(row), validation=True)),
        can_manage=writable and courses.manage(), can_write_summary=writable and courses.manage() and notes.can_write(),
        documents=chart_rows and chart_rows["rows"],
        can_write_document=bool(writable and chart_rows is not None and charts.can_write()),
        templates=doctors.quiet(lambda: medical_templates.document_options(patient, encounter, episode)) or [],
    ))


def bound_chart(name, row, lock=False):
    doc = charts.read(name, lock=lock, kind="Communication")
    if (doc.patient, doc.encounter_key, doc.patient_episode) != (row.patient, row.encounter_key, row.name):
        courses.deny()
    return doc


@frappe.whitelist(methods=["GET"])
def participants(patient, encounter, episode):
    row = course(patient, encounter, episode)
    return no_store(notes.get_options(patient, row.company, encounter)["users"])


@frappe.whitelist(methods=["GET"])
def document_state(patient, encounter, episode, name):
    row = course(patient, encounter, episode)
    doc = bound_chart(name, row)
    state = document_v10_documents.detail(doc.name)
    archives = [r for r in state.get("requests", []) if r["kind"] == "ArchiveRequest"]
    return no_store(dict(name=name, expected=state["modified"], digest=state["content_digest"],
        signature=state["signature_status"], archive=state["archive_status"],
        request_name=archives[-1]["name"] if archives else None,
        can_sign=bool(state["permissions"]["sign"]), can_archive=bool(state["permissions"]["archive"]),
        archive_ready=state["provider"].get("archive") == "Ready",
        can_query=bool(archives and document_v10_signing.archive_actor())))


@frappe.whitelist(methods=["POST"])
@atomic
def apply(data):
    data = frappe._dict(frappe.parse_json(data))
    action = data.action
    if action in ("sign_document", "archive_document", "query_archive"):
        row = course(data.patient, data.encounter, data.episode)
        doc = bound_chart(data.name, row)
        native = {"sign_document": "sign_request", "archive_document": "archive_send",
                  "query_archive": "archive_query"}[action]
        if native == "archive_send" and data.confirmed is not True:
            frappe.throw("请确认将当前版本提交医院病案归档。")
        return documents.command(native, data.request, dict(name=doc.name, expected_modified=data.expected,
            expected_digest=data.digest, confirmed=data.confirmed, request_name=data.request_name))
    row = course(data.patient, data.encounter, data.episode, write=True)
    if action == "link_assessment":
        doc, identity = courses.source("assessments", data.name, lock=True)
        if (doc.status != "Completed" or doc.docstatus != 1 or marker(doc.name,lock=True)["status"] != "Current"
                or not identity["context_verified"]
                or identity["encounter_key"] != row.encounter_key):
            frappe.throw("请选择本次就诊已提交且仍然有效的评估。")
        if doc.get("stage") in ("Interim","Final"):
            from frappe.utils import now_datetime
            from rehab.interim_rules import in_window
            if not in_window(doc.assessed_at, row, now_datetime()):
                frappe.throw("请核对评估日期与当前疗程范围。")
        return courses.add_source(row.name, "assessments", doc.name, data.request, confirmed=data.confirmed)
    if action == "close":
        if data.get("stamp") is not None:
            return courses.close_episode(row.name,data.expected,data.reason,data.confirmed,expected_check=data.stamp)
        return courses.close_episode(row.name, data.expected, data.reason, data.confirmed)
    if action in ("save_summary", "archive_summary"):
        courses.require_manage()
        if data.name:
            linked = courses.selected_sources(row.name, row.patient, row.encounter_key)["sources"]["cases"]
            if data.name not in linked:
                courses.deny()
            existing = notes.get_note(data.name)
            if existing["kind"] != "Summary":
                courses.deny()
            if action == "archive_summary":
                for ref in (existing.get("payload") or {}).get("sources",[]):
                    if ref["section"]=="assessments":
                        task, _ = courses.source("assessments", ref["name"],lock=True)
                        if task.stage=="Final":
                            from rehab.course_closure import validate_final
                            validate_final(row,task.name)
                return notes.archive(data.name, data.revision, data.confirmed)
            payload = dict(existing["payload"], title=data.title, summary=data.summary)
            if data.participants is not None:
                payload["participants"] = data.participants
            payload["sources"] = [{k: item[k] for k in ("name", "section", "scope", "modified")}
                                  for item in payload["sources"]]
            if data.get("reference"):
                from rehab.course_closure import add_reference
                add_reference(row,payload,data.reference)
            return notes.edit(data.name, data.revision, payload)
        if action == "archive_summary":
            frappe.throw("请先保存小结草稿。")
        payload = dict(title=data.title, body="", summary=data.summary,
                       participants=data.participants or [frappe.session.user], sources=[])
        if data.get("reference"):
            from rehab.course_closure import add_reference
            add_reference(row,payload,data.reference)
        item = notes.create(row.patient, row.company, row.encounter_key, "Summary", payload, data.request)
        courses.add_source(row.name, "cases", item["name"], data.request, confirmed=data.confirmed)
        return item
    if action in ("save_document", "submit_document"):
        if data.name:
            bound_chart(data.name, row, lock=True)
        if action == "submit_document":
            return documents.command("document_submit", data.request, dict(
                name=data.name, expected_modified=data.expected, confirmed=data.confirmed,
                signers=[dict(user=frappe.session.user, role="Physician")], patient_required=False,
            ))
        return documents.command("document_save", data.request, dict(kind="Communication", name=data.name,
            expected_modified=data.expected, content=data.content, medical_template=data.template,
            patient=row.patient, encounter=row.encounter_key, episode=row.name))
    frappe.throw("无效的疗程文书操作。")
