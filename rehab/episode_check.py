"""One set of checks for the physician preview and the locked episode close."""

import frappe
from frappe.utils import now_datetime

from rehab import patient_episode_api as episodes
from rehab.assessment_rules import digest
from rehab.clinical_v8_reports import marker
from rehab.interim_rules import in_window
from rehab.patient_episode_rules import LINK, SOURCES, order_closeable, source_digest
from rehab.protocol_api import checked
from rehab.treatment_hold_api import active_for, order_stopped


def _session_ok(task, order):
    if not task.therapy_session:
        return False
    row = frappe.db.get_value(
        "Therapy Session",
        task.therapy_session,
        ["docstatus", "patient", "company", "therapy_type", "rehab_order", "rehab_treatment_task"],
        as_dict=True,
    )
    return bool(
        row
        and row.docstatus == 1
        and row.patient == task.patient
        and row.company == task.company
        and row.therapy_type == task.therapy_type
        and row.rehab_order == order.name
        and (
            order.get("content_schema") not in ("rehab-order-v3", "rehab-order-v4")
            or row.rehab_treatment_task == task.name
        )
    )


def _treatment(order, lock, now, problems):
    if any(item.status == "Active" for item in active_for(order, lock=lock)):
        problems["hold"] = "关联治疗仍有未解除的暂停，请先按实际情况处理。"
    if frappe.db.exists(
        "Rehab Treatment Task",
        {"rehab_order": order.name, "status": ["in", ["Scheduled", "Accepted"]]},
    ):
        problems["therapy"] = "仍有未完成的关联治疗任务，请先处理。"
    if frappe.db.exists(
        "Rehab Nursing Task",
        {"rehab_order": order.name, "status": ["in", ["Assigned", "Verified", "Mismatch"]]},
    ):
        problems["nursing"] = "仍有未完成的关联护理任务，请先处理。"
    completed = frappe.get_all(
        "Rehab Treatment Task",
        filters={"rehab_order": order.name, "status": "Completed"},
        fields=["name", "therapy_session", "patient", "company", "therapy_type"],
        order_by="name asc",
        limit_page_length=10001,
    )
    if len(completed) > 10000:
        frappe.throw("治疗记录过多，请先核对。")
    if any(not _session_ok(task, order) for task in completed):
        problems["records"] = "已完成治疗任务与提交的治疗记录不一致，请先核对。"
    if not checked(order_closeable, order, len(completed), now.date()) and not order_stopped(
        order, lock=lock
    ):
        problems["order"] = (
            "关联医嘱仍可继续治疗，请先按医嘱流程处理，或在已完成全部计划次数后结束。"
        )
    return [(task.name, task.therapy_session) for task in completed]


def inspect(doc, *, lock=False):
    """Only the closing action takes row locks. Hidden task identities stay server-side."""
    names = frappe.get_all(
        LINK,
        filters={"episode": doc.name, "status": ["in", ["Pending", "Active"]]},
        pluck="name",
        order_by="name",
        limit_page_length=episodes.MAX + 1,
    )
    if len(names) > episodes.MAX:
        frappe.throw("来源关联过多，请先核对。")
    problems = {}
    links = []
    for name in names:
        link, _, current = episodes.read_link(name, doc, lock=lock, allow_stale=True)
        if link.status == "Pending":
            problems["pending"] = "仍有待复核的历史来源，请先处理。"
        elif not current:
            problems["stale"] = "关联来源身份已变化，请先核对。"
        else:
            links.append(link)

    revisions = []
    orders = []
    finals = []
    summaries = []
    now = now_datetime()
    for link in sorted(links, key=lambda item: (SOURCES[item.section], item.source_name)):
        row, identity = episodes.source(link.section, link.source_name, lock=lock)
        if source_digest(identity) != link.source_digest:
            problems["stale"] = "关联来源身份已变化，请先核对。"
            continue
        revisions.append([link.name, str(link.modified), link.source_digest, str(row.modified)])
        if link.section == "orders":
            orders.append(row)
        elif link.section == "assessments":
            if row.status in ("Assigned", "In Progress"):
                problems["assessment"] = "仍有未完成的关联评估任务，请先处理。"
            if (
                row.status == "Completed"
                and row.docstatus == 1
                and row.stage == "Final"
                and in_window(row.assessed_at, doc, now)
                and marker(row.name, lock=lock)["status"] == "Current"
            ):
                finals.append(row.name)
        elif link.section == "cases" and row.kind == "Summary" and row.status == "Archived":
            summaries.append(row.name)
    treated = False
    for order in orders:
        if lock and not frappe.db.sql(
            "select name from `tabRehab Order` where name=%s for update nowait", (order.name,)
        ):
            episodes.deny()
        tasks = _treatment(order, lock, now, problems)
        revisions.append(tasks)
        treated = treated or bool(tasks)
    if treated and not finals:
        problems["final"] = "已有完成的治疗，请关联本疗程日期内已归档且仍有效的终期评估。"
    if treated and not summaries:
        problems["summary"] = "已有完成的治疗，请先完成并归档本疗程康复小结。"
    if doc.status != "Active":
        problems["closed"] = "该康复诊疗过程已经结束。"
    stamp = digest(
        [
            doc.name,
            str(doc.modified),
            str(now.date()),
            revisions,
            finals,
            summaries,
            sorted(problems),
        ]
    )
    return dict(
        ready=not problems,
        stamp=stamp,
        modified=str(doc.modified),
        checked_at=str(now),
        required=treated,
        orders=len(orders),
        finals=len(finals),
        summaries=len(summaries),
        issues=[dict(code=code, message=text) for code, text in problems.items()],
    )
