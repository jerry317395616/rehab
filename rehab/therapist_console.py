"""Treatment progression for the console, using the same workflow commands as Desk."""

import frappe
from frappe.utils import get_system_timezone, nowdate

from rehab import charge_access as A, treatment_v9_store as S
from rehab.screening_api import atomic

TABS = ("Arrival", "Claim", "Ready", "Running", "Review", "Completed", "Exception")
ARRIVED = {"Waiting", "Called", "Present", "Arrived"}
ACTIONS = {"checkin_arrive", "execution_claim", "execution_identity", "execution_risk",
           "execution_start", "execution_observe", "execution_finish", "interrupt_submit", "treatment_not_completed"}


def safe_read(operation, fallback):
    messages = list(frappe.local.message_log or [])
    try:
        return operation()
    except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError) as error:
        return {**fallback, "reason": str(error)}
    finally:
        frappe.local.message_log = messages


def arrival(task):
    from rehab import treatment_v9_checkin as checkin

    if task.get("rehab_group_session"):
        from rehab.therapy_bookings import assert_arrived

        def group_state():
            assert_arrived(task)
            return dict(status="Arrived", label="已登记团体到场")

        return safe_read(group_state, dict(status="Unknown", label="团体场次到场待核对"))
    value = safe_read(lambda: checkin.state(task), dict(status="Unknown", label="到诊状态待核对"))
    return {key: value.get(key) for key in ("status", "label", "actual_at", "queue_number", "reason")}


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


@frappe.whitelist(methods=["GET"])
def options():
    S.access()
    return A.no_store(dict(date=nowdate(), timezone=get_system_timezone(),
                           scope="mine" if "Rehab Therapist" in S.roles() else "visible"))


@frappe.whitelist(methods=["POST"])
@atomic
def command(action, request, data):
    S.access()
    from rehab import treatment_v9_api
    from rehab.protocol_api import actor_lock

    if action not in ACTIONS or not S.can_write():
        A.fail("当前账号不能办理此项治疗操作。", frappe.PermissionError)
    actor_lock()
    if action in {"execution_claim", "execution_start"} and not frappe.db.exists(S.OP, {
        "actor": frappe.session.user, "request_id": request,
    }):
        value = frappe.parse_json(data)
        if not isinstance(value, dict):
            A.fail("治疗操作参数无效。")
        task, order = S.scheduling._locked_task(value.get("name"), value.get("expected_modified"))
        if order.care_setting != "Bedside" and arrival(task)["status"] not in ARRIVED:
            A.fail("请先确认本次预约的到诊记录，再办理接单或开始治疗。")
    return A.no_store(treatment_v9_api.command(action, request, data))


@frappe.whitelist(methods=["GET"])
def queue(date=None, tab="", keyword="", scope="", current=1, page_size=20):
    S.access()
    from rehab.treatment_v9_execution import all_tasks

    if tab and tab not in TABS:
        A.fail("治疗工作站状态无效。")
    current = A.integer(current, 1, 10000)
    size = A.integer(page_size, 1, 50)
    keyword = A.text(keyword, 100, empty=True).casefold()
    tasks, _ = all_tasks(dict(date=date, scope=scope))
    rows = []
    for row in tasks:
        if not any(keyword in str(row.get(field) or "").casefold()
                   for field in ("name", "patient", "patient_name", "therapy_type", "rehab_order")):
            continue
        state = None
        if row["status"] in {"Scheduled", "Accepted"} and not row.get("actual_execution") and row.get("care_setting") != "Bedside":
            state = arrival(frappe.get_doc(S.scheduling.TASK, row["name"]))
        entry = {key: row.get(key) for key in ("name", "patient_name", "therapy_type", "rehab_order",
                "starts_at", "ends_at", "assigned_to_name", "claim_notice", "execution")}
        entry.update(phase=phase(row, (state or {}).get("status")), arrival=state)
        if not tab or entry["phase"] == tab:
            rows.append(entry)
    offset = (current - 1) * size
    return A.no_store(dict(data=rows[offset:offset + size], total=len(rows), success=True))


@frappe.whitelist(methods=["GET"])
def detail(name, episode=""):
    S.access()
    from rehab import execution_api, execution_charging, onsite_api, treatment_v9_checkin, treatment_workstation_api
    from rehab.execution_document_api import get_state

    value = treatment_workstation_api.get_task(name, episode=episode)
    task = S.scheduling._read(name)
    value["arrival"] = arrival(task)
    readiness = {}
    if (task.status in {"Scheduled", "Accepted"} and not task.get("rehab_group_session")
            and value["arrival"]["status"] == "Not Arrived"):
        readiness = safe_read(lambda: treatment_v9_checkin.arrival_preflight(task.name), {})
    value["can_arrive"] = bool(readiness.get("allowed"))
    value["arrival_blocker"] = readiness.get("reason")
    value["run"] = execution_api.get_execution(name)
    run = value["run"]["execution"]
    value["own"] = task.assigned_to == frappe.session.user and "Rehab Therapist" in S.roles()
    value["onsite"] = None
    value["documents"] = None
    value["plans"] = []
    if value["own"] and task.status == "Accepted" and not run and value.get("episode"):
        value["onsite"] = safe_read(lambda: onsite_api.get_state(name, value["episode"]), {})
    if run and run["status"] == "Ended" and task.status != "Completed":
        state = safe_read(lambda: get_state(name), {})
        document = state.get("document") or {}
        value["documents"] = {key: state.get(key) for key in ("can_result", "can_create", "reason", "native_records")}
        value["documents"]["document"] = {key: document.get(key) for key in ("name", "title", "version", "fresh", "verified", "parties")}
        if state.get("can_result") and value["own"] and A.can("Therapy Plan", "read"):
            value["plans"] = frappe.get_list("Therapy Plan", filters=dict(
                rehab_order=task.rehab_order, patient=task.patient, company=task.company,
                docstatus=int(frappe.get_meta("Therapy Plan").is_submittable), status=["!=", "Cancelled"]),
                fields=["name"], order_by="creation desc", limit_page_length=100)
    value["billing"] = execution_charging.task_status(task)
    return A.no_store(value)


@frappe.whitelist(methods=["POST"])
def signing_options(name):
    S.access()
    from rehab import consent_api, execution_api
    from rehab.execution_document_api import get_state

    task, _, run = execution_api._read(name)
    execution_api._own(task, run)
    if not get_state(name)["can_create"]:
        A.fail("当前没有可发出的执行文书，请核对已有文书状态。")
    candidates = []
    for page in range(1, 102):
        result = consent_api.get_templates(task.company, page)
        candidates.extend(row for row in result["rows"] if row["template"]["status"] == "Published"
                          and row["content"]["purpose"] == "TreatmentSigning")
        if not result["has_more"]:
            break
    options = consent_api.get_options(task.company, run.doctype, run.name)
    return A.no_store(dict(templates=candidates, grants=[{"name": grant["name"]} for grant in options["accesses"]],
                           users=options["users"]))
