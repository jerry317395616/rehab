"""Treatment progression for the console, using the same workflow commands as Desk."""
from rehab.function_access import business_whitelist
from rehab.console_menu import THERAPIST_STATION, require_workstation

import frappe
from frappe.utils import get_system_timezone, now_datetime, nowdate

from rehab import charge_access as A, treatment_v9_store as S
from rehab.screening_api import atomic

from rehab.treatment_progress import ARRIVED, CHECKIN, TABS, page, phase, progress, queue_actions

ACTIONS = {*CHECKIN, "checkin_arrive", "execution_claim", "execution_identity", "execution_risk",
           "execution_start", "execution_observe", "execution_finish", "interrupt_submit", "treatment_not_completed"}


def safe_read(operation, fallback):
    messages = list(frappe.local.message_log or [])
    try:
        return operation()
    except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError) as error:
        return {**fallback, "reason": str(error)}
    finally:
        frappe.local.message_log = messages


def access():
    require_workstation(THERAPIST_STATION)
    S.access()


def arrival(task):
    from rehab import treatment_v9_checkin as checkin

    if task.get("rehab_group_session"):
        from rehab.therapy_bookings import assert_arrived

        def group_state():
            assert_arrived(task)
            return dict(status="Arrived", label="已登记团体到场")

        return safe_read(group_state, dict(status="Unknown", label="团体场次到场待核对"))
    value = safe_read(lambda: checkin.state(task), dict(status="Unknown", label="到诊状态待核对"))
    return {key: value.get(key) for key in ("status", "label", "actual_at", "queue_number", "reason", "modified", "calls", "last_called_at")}


@business_whitelist(methods=["GET"])
def options():
    access()
    return A.no_store(dict(date=nowdate(), timezone=get_system_timezone(),
                           scope="mine" if "Rehab Therapist" in S.roles() else "visible"))


@business_whitelist(methods=["POST"])
@atomic
def command(action, request, data):
    access()
    from rehab import treatment_v9_api
    from rehab.protocol_api import actor_lock

    if action not in ACTIONS or not S.can_write():
        A.fail("当前账号不能办理此项治疗操作。", frappe.PermissionError)
    actor_lock()
    if action in {*CHECKIN, "execution_claim", "execution_start"} and not frappe.db.exists(S.OP, {
        "actor": frappe.session.user, "request_id": request,
    }):
        value = frappe.parse_json(data)
        if not isinstance(value, dict):
            A.fail("治疗操作参数无效。")
        if action in CHECKIN:
            from rehab import treatment_v9_checkin as checkin
            from rehab.protocol_api import version

            if value.get("task") or not value.get("name"):
                A.fail("请使用当前治疗任务办理候诊。")
            task, order, _ = checkin.task_context(value["name"], lock=True, for_arrival=True)
            version(task, value.get("task_version"))
            if (task.assigned_to != frappe.session.user or "Rehab Therapist" not in S.roles()
                    or task.get("rehab_group_session") or order.care_setting == "Bedside"):
                A.fail("仅本次个人预约的责任治疗师可办理候诊。", frappe.PermissionError)
            if action not in queue_actions(arrival(task)["status"]):
                A.fail("候诊状态已变更，请刷新任务核对。")
        else:
            task, order = S.scheduling._locked_task(value.get("name"), value.get("expected_modified"))
        if action not in CHECKIN and order.care_setting != "Bedside" and arrival(task)["status"] not in ARRIVED:
            A.fail("请先确认本次预约的到诊记录，再办理接单或开始治疗。")
    return A.no_store(treatment_v9_api.command(action, request, data))


def _daily_counts(date):
    access()
    from rehab.treatment_v9_execution import all_tasks

    # Neither total nor Review depends on the arrival state. Avoid reading check-in ledgers.
    tasks, _ = all_tasks(dict(date=date, scope="mine"))
    return {"tasks": len(tasks), "Review": sum(phase(row, None) == "Review" for row in tasks)}


@business_whitelist(methods=["GET"])
def queue(date=None, tab="", keyword="", scope="", current=1, page_size=20):
    access()
    from rehab.treatment_v9_execution import all_tasks

    if tab and tab not in (*TABS, "Attention"):
        A.fail("治疗工作站状态无效。")
    current = A.integer(current, 1, 10000)
    size = A.integer(page_size, 1, 50)
    keyword = A.text(keyword, 100, empty=True).casefold()
    tasks, _ = all_tasks(dict(date=date, scope=scope))
    now = now_datetime()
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
        entry.update(progress(row, state, now), arrival=state)
        rows.append(entry)
    return A.no_store(dict(page(rows, tab, current, size), now=str(now)))


def _handoff(name):
    from rehab.interruption_api import get_state

    state = get_state(name)
    handoff = state["handoff"] or {}
    return dict(status=state["status"], receiver=handoff.get("receiver_name"),
                recorded_at=handoff.get("recorded_at"), reason=handoff.get("reason"),
                handling=handoff.get("handling"), received=any(
                    row["action"] == "Received" for row in state["events"]
                ), decision=(state["review"] or {}).get("decision"),
                makeup_task=state["makeup_task"])


def _billing(task):
    from rehab import execution_charging as charges

    if not task.get("therapy_session"):
        return {"state": "Unverified"}
    if not A.can(charges.INVOICE, "read"):
        if not frappe.db.get_value("Therapy Type", task.therapy_type, charges.FLAG):
            return {"state": "NotEnabled"}
        return {"state": "Referred"}
    result = charges.task_status(task)
    if not result:
        return {"state": "Unverified"}
    if result["state"] == "Pending":
        # The absence of a visible invoice is not proof of pending billing.
        queue = charges.get_queue(view="Pending", keyword=task.therapy_session)
        source = next((item for item in queue["data"] if item["name"] == task.therapy_session
                       and item["rehab_treatment_task"] == task.name), None)
        return {"state": source["state"] if source else "Referred"}
    return result


@business_whitelist(methods=["GET"])
def detail(name, episode=""):
    access()
    from rehab import execution_api, onsite_api, treatment_v9_checkin, treatment_workstation_api

    value = treatment_workstation_api.get_task(name, episode=episode)
    task = S.scheduling._read(name)
    value["arrival"] = arrival(task)
    readiness = {}
    if (task.status in {"Scheduled", "Accepted"} and not task.get("rehab_group_session")
            and value["arrival"]["status"] in ("Not Arrived", "Stale")):
        readiness = safe_read(lambda: treatment_v9_checkin.arrival_preflight(task.name), {})
    value["can_arrive"] = bool(readiness.get("allowed"))
    value["arrival_blocker"] = readiness.get("reason")
    value["run"] = execution_api.get_execution(name)
    run = value["run"]["execution"]
    value["own"] = task.assigned_to == frappe.session.user and "Rehab Therapist" in S.roles()
    value["onsite"] = None
    value["can_finalize"] = bool(value["run"]["can_complete"] and task.status == "Accepted")
    value["plans"] = []
    if value["own"] and task.status == "Accepted" and not run and value.get("episode"):
        value["onsite"] = safe_read(lambda: onsite_api.get_state(name, value["episode"]), {})
        from rehab.execution_rules import start_availability
        value["start_window"] = start_availability(task, now_datetime())
    if value["can_finalize"]:
        from rehab.execution_document_api import plan_options
        value["plans"] = [{"name": name} for name in plan_options(task)]
    value["checkin_actions"] = []
    allowed = queue_actions(value["arrival"]["status"])
    if (allowed and not run and value["own"] and not task.get("rehab_group_session")
            and value["identity"].get("care_setting") != "Bedside"):
        check = safe_read(lambda: treatment_v9_checkin.arrival_preflight(task.name), {})
        if check.get("allowed"):
            value["checkin_actions"] = allowed
        else:
            value["arrival_blocker"] = check.get("reason")
    if run and run["status"] == "Interrupted":
        value["handoff"] = safe_read(lambda: _handoff(name), dict(status="Unavailable"))
    value["billing"] = None
    if task.status == "Completed":
        billing = safe_read(lambda: _billing(task), dict(state="Unverified"))
        value["billing"] = {k: billing[k] for k in ("state", "has_return") if k in billing}
    return A.no_store(value)
