"""Permission-scoped dashboard measures with explicit clinical source boundaries."""
import frappe
from rehab.protocol_permissions import fields_allowed

MAX_GROUPS = 5000
MAX_REVIEW_EVENTS = 500


def native_plan_patients():
    """Count distinct visible patients with native plans in progress.

    This is a native-plan measure, not the hospital-wide patient census. A
    plan is In Progress only after some, but not all, planned sessions have
    been recorded by Healthcare. No result is returned if scope is incomplete.
    """
    dependencies = (("Therapy Plan", {"patient", "company", "status"}),
                    ("Patient", set()), ("Company", set()))
    if not all(frappe.has_permission(dt, "read") and fields_allowed(dt, fields)
               for dt, fields in dependencies):
        return {"count": None, "reason": "当前账号不能完整读取治疗计划、患者或机构。"}
    # Plan hooks cannot be applied to grouped rows. Patient and company hooks
    # can be applied to each distinct link after the list-query restrictions.
    hooks = frappe.get_hooks("has_permission") or {}
    if hooks.get("Therapy Plan"):
        return {"count": None, "reason": "治疗计划包含逐条权限规则，请使用明细核对。"}
    try:
        patient_query = frappe.get_list("Patient", fields=["name"], limit_page_length=0, run=False)
        company_query = frappe.get_list("Company", fields=["name"], limit_page_length=0, run=False)
        plan = frappe.qb.DocType("Therapy Plan")
        query = frappe.get_list("Therapy Plan", filters={"docstatus": 0, "status": "In Progress"},
            fields=["patient", "company"], group_by="patient, company", order_by="patient asc, company asc",
            limit_page_length=MAX_GROUPS + 1, run=False)
        rows = query.where(plan.patient.isin(patient_query)).where(plan.company.isin(company_query)).run(as_dict=True)
        if len(rows) > MAX_GROUPS:
            return {"count": None, "reason": "数据超过工作台完整统计范围，请使用明细报表。"}
        decisions = {}
        def allowed(dt, name):
            if not hooks.get(dt):
                return True  # the permission-filtered subquery already matched
            key = (dt, name)
            if key not in decisions:
                decisions[key] = bool(frappe.has_permission(dt, "read", doc=frappe.get_doc(dt, name)))
            return decisions[key]
        patients = {row.patient for row in rows if allowed("Patient", row.patient) and allowed("Company", row.company)}
        return {"count": len(patients), "reason": "状态为进行中的原生治疗计划，按患者去重；不等同全院在治患者。"}
    except frappe.PermissionError:
        return {"count": None, "reason": "当前账号不能完整读取治疗计划、患者或机构。"}


def physician_assessments(first, today):
    """Rank archived physician-assigned assessments, not all physician work."""
    dt = "Rehab Assessment Task"
    if not (frappe.has_permission(dt, "read") and fields_allowed(dt, {"assigned_to", "assigned_role", "submitted_at"})):
        return {"available": False, "rows": []}
    try:
        rows = frappe.get_list(dt, filters={"docstatus": 1, "assigned_role": "Rehab Physician",
            "submitted_at": ["between", [f"{first} 00:00:00", f"{today} 23:59:59.999999"]]},
            fields=["assigned_to", {"COUNT": "name", "as": "completed"}], group_by="assigned_to",
            order_by="completed desc, assigned_to asc", limit_page_length=10)
        return {"available": True, "rows": rows}
    except frappe.PermissionError:
        return {"available": False, "rows": []}


def clinical_review_workload(first, today):
    """Count visible clinical review events; never infer signature or performance.

    Listing applies event and parent query restrictions. Check document hooks and
    linked patient/company access again, because grouped queries cannot enforce
    document-level hooks. A bounded result is complete or unavailable, never a
    silently truncated ranking.
    """
    from rehab.assessment_api import _visible_link

    unavailable = {"available": False, "rows": [], "reason": "当前账号不能完整读取医嘱签收记录及关联资料。"}
    dependencies = (("Rehab Order Event", {"rehab_order", "action", "from_status", "to_status", "actor", "event_time"}),
                    ("Rehab Order", {"patient", "company"}), ("Patient", set()), ("Company", set()))
    if not all(frappe.has_permission(dt, "read") and fields_allowed(dt, fields) for dt, fields in dependencies):
        return unavailable
    try:
        events = frappe.get_list("Rehab Order Event", filters={
            "action": ["in", ["Accepted", "Rejected"]],
            "event_time": ["between", [f"{first} 00:00:00", f"{today} 23:59:59.999999"]],
        }, fields=["name", "rehab_order", "action", "from_status", "to_status", "actor"],
            order_by="event_time desc, name asc", limit_page_length=MAX_REVIEW_EVENTS + 1)
        if len(events) > MAX_REVIEW_EVENTS:
            return {"available": False, "rows": [], "reason": "签收事件超过工作台完整统计范围，请通过医嘱明细核对。"}
        parents, links, totals = {}, {}, {}
        for event in events:
            if (not event.actor or event.from_status != "Pending Review" or
                (event.action, event.to_status) not in (("Accepted", "Awaiting Signature"), ("Rejected", "Rejected"))):
                continue
            if event.rehab_order not in parents:
                order = frappe.get_doc("Rehab Order", event.rehab_order)
                parents[event.rehab_order] = order if frappe.has_permission("Rehab Order", "read", doc=order) else None
            order = parents[event.rehab_order]
            if not order:
                continue
            if not frappe.has_permission("Rehab Order Event", "read", doc=frappe.get_doc("Rehab Order Event", event.name)):
                continue
            for dt, name in (("Patient", order.patient), ("Company", order.company)):
                if (dt, name) not in links:
                    links[dt, name] = _visible_link(dt, name)
            if not (links["Patient", order.patient] and links["Company", order.company]):
                continue
            item = totals.setdefault(event.actor, {"actor": event.actor, "accepted": 0, "rejected": 0})
            item["accepted" if event.action == "Accepted" else "rejected"] += 1
        rows = sorted(totals.values(), key=lambda x: (-(x["accepted"] + x["rejected"]), x["actor"]))[:10]
        return {"available": True, "rows": rows, "reason": ""}
    except frappe.PermissionError:
        return unavailable
