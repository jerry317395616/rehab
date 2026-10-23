"""Frappe 17 query compatibility for the native patient progress distribution."""

import frappe


@frappe.whitelist()
def get_therapy_sessions_distribution_data(patient, field):
    if field not in ("therapy_type", "exercise_type"):
        frappe.throw("仅支持按治疗项目或运动训练动作统计。", frappe.ValidationError)
    if not isinstance(patient, str) or not patient.strip():
        frappe.throw("请指定患者。", frappe.ValidationError)

    frappe.get_doc("Patient", patient).check_permission("read")
    session_filters = {"patient": patient, "docstatus": 1}
    count_fields = [field, {"COUNT": "*", "as": "total"}]

    if field == "therapy_type":
        rows = frappe.get_list(
            "Therapy Session", filters=session_filters, fields=count_fields,
            group_by=field, order_by=field, limit_page_length=0,
        )
    else:
        # get_list retains role, owner, User Permission and query-hook restrictions.
        sessions = frappe.get_list(
            "Therapy Session", filters=session_filters, pluck="name", limit_page_length=0,
        )
        if not sessions:
            return {"labels": [], "datasets": [{"values": []}]}
        rows = frappe.get_list(
            "Exercise", parent_doctype="Therapy Session",
            filters={
                "parenttype": "Therapy Session", "parentfield": "exercises",
                "parent": ["in", sessions], "docstatus": 1,
            },
            fields=count_fields, group_by=field, order_by=field, limit_page_length=0,
        )

    # Keep labels and values aligned when legacy records have no grouping value.
    rows = [row for row in rows if row.get(field) is not None]
    return {
        "labels": [row[field] for row in rows],
        "datasets": [{"values": [int(row["total"]) for row in rows]}],
    }
