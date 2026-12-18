"""Read-only, permission-filtered clinical views and lifecycle checks for linked units."""

import frappe
from frappe.utils import add_days, getdate, now_datetime

from rehab import charge_access as A, department_mapping as links, medical_staff as staff
from rehab.console.navigation import require_staff


def _filters(company, medical):
    now = now_datetime()
    scope = {"company": company} if company else {}
    common = dict(scope, department=medical)
    backlog = dict(common, status=["in", ["Scheduled", "Accepted"]])
    return {
        "teams": ("Rehab Therapy Team", dict(common, enabled=1), "启用的治疗组"),
        "resources": ("Rehab Resource", dict(common, enabled=1), "启用的治疗资源"),
        "plans": (
            "Rehab Staff Roster Plan",
            dict(common, enabled=1, ends_on=[">=", getdate()]),
            "有效排班计划",
        ),
        "slots": (
            "Rehab Staff Roster Slot",
            dict(common, enabled=1, ends_at=[">=", now]),
            "未结束班次",
        ),
        "tasks": ("Rehab Treatment Task", backlog, "未完成治疗任务"),
        "bookings": ("Rehab Treatment Task", dict(backlog, starts_at=[">=", now]), "未来预约"),
        "orders": (
            "Rehab Order",
            dict(
                scope,
                clinical_department=medical,
                status=["in", ["Pending Review", "Awaiting Signature", "Authorized"]],
                end_date=[">=", getdate()],
            ),
            "待审或有效医嘱",
        ),
    }


def _checks(company, medical):
    for key, (doctype, filters, label) in _filters(company, medical).items():
        yield key, doctype, filters, label
        if key == "orders":
            # Open-ended prescriptions also depend on the clinical department.
            yield key, doctype, dict(filters, end_date=["is", "not set"]), label


def _providers(company, medical, lock=False, visible=False):
    # Legacy profiles may derive the owning institution from their employee.
    from rehab.department_directory import readable

    fields = ["department", "status", "employee", staff.COMPANY]
    filters = dict(department=medical, status="Active")
    if visible:
        if not readable(staff.TYPE, fields):
            return None
        rows = A.query(staff.TYPE, fields=fields, filters=filters, limit=None)
    else:
        rows = frappe.db.get_values(staff.TYPE, filters, fields, as_dict=True, for_update=lock)
    return sum(1 for r in rows if not company or staff._owned_company(r) == company)


def workload(company, medical):
    from rehab.department_directory import readable

    result = {}
    if not medical:
        return result
    match = ["in", medical]
    count = _providers(company, match, visible=True)
    if count is not None:
        result["practitioners"] = count
    for key, dt, filters, _ in _checks(company, match):
        if readable(dt, filters):
            rows = A.query(
                dt,
                fields=[{"COUNT": "name", "as": "total"}],
                filters=filters,
                order_by=None,
                limit=1,
            )
            result[key] = result.get(key, 0) + (int(rows[0].total) if rows else 0)
    return result


def blockers(medical, company=None, lock=False):
    """Only disclose dependency types, never hidden counts or patient identifiers."""
    if company and len(links.active_query(company, medical, lock=lock).run()) > 1:
        return []
    result = []
    if _providers(company, medical, lock=lock):
        result.append("在用医务人员")
    for key, dt, filters, label in _checks(company, medical):
        if (
            key != "bookings"
            and label not in result
            and frappe.db.get_value(dt, filters, "name", for_update=lock)
        ):
            result.append(label)
    return result


def ensure_unused(medical, company=None):
    reasons = blockers(medical, company, lock=True)
    if reasons:
        A.fail("暂不能停用，请先处理：" + "、".join(reasons) + "。")


@frappe.whitelist(methods=["GET"])
def mapping_impact(name):
    require_staff()
    doc = A.checked(links.TYPE, name, "write")
    dept = links.parent(doc.department, write=True)
    if (
        doc.company != dept.company
        or doc.disabled
        or "disabled" not in A.fields(links.TYPE, links.FIELDS, "write")
    ):
        A.fail("无法停用此关联。", frappe.PermissionError)
    A.checked("Medical Department", doc.medical_department)
    from rehab.department_directory import can_link

    if not can_link():
        A.fail("缺少科室关联权限。", frappe.PermissionError)
    return A.no_store(
        dict(
            blocked=blockers(doc.medical_department, dept.company),
            impact=workload(dept.company, [doc.medical_department]),
            shared=len(links.active_query(dept.company, doc.medical_department).run()) > 1,
        )
    )


@frappe.whitelist(methods=["GET"])
def workspace(department, section, date=None):
    """Derive both company and clinical identifiers from the authorized department."""
    from rehab.department_directory import _department, _relationships, can_link, readable
    from rehab.roster_board import catalog
    from rehab.team_console import labels

    require_staff()
    dept = _department(department)
    if not can_link():
        A.fail("缺少科室关联权限。", frappe.PermissionError)
    medical = _relationships([dept.name])[dept.name]
    if not medical:
        return A.no_store({"rows": []})
    allowed = A.query(
        "Medical Department", fields=["name"], filters={"name": ["in", medical]}, limit=None
    )
    ids = [r.name for r in allowed]
    if not ids:
        A.fail("无可查看的医疗科室。", frappe.PermissionError)
    if section == "projects":
        projects = {}
        for unit in ids:
            for key, label in catalog(dept.company, unit).items():
                row = projects.setdefault(key, dict(name=key, project=label, units=[]))
                row["units"].append(unit)
        return A.no_store(dict(rows=list(projects.values())))
    scope = dict(company=dept.company, department=["in", ids], enabled=1)
    if section == "teams":
        dt, fields, order = "Rehab Therapy Team", ["team_name"], "team_name"
    elif section == "resources":
        dt, fields, order = (
            "Rehab Resource",
            ["resource_type", "resource_name"],
            "resource_type, resource_name",
        )
    elif section == "roster":
        dt, fields, order = (
            "Rehab Staff Roster Slot",
            ["therapist", "starts_at", "ends_at", "work_kind"],
            "starts_at",
        )
        start = getdate(A.text(date, 10)) if date else getdate()
        scope["work_date"] = ["between", [start, add_days(start, 6)]]
    else:
        A.fail("不支持的科室视图。")
    if not readable(dt, set(scope) | set(fields)):
        A.fail("缺少该科室业务的读取权限。", frappe.PermissionError)
    rows = A.query(
        dt, fields=["name", "department", *fields], filters=scope, order_by=order, limit=None
    )
    if section == "roster":
        names = labels({r.therapist for r in rows})
        for row in rows:
            row["staff_name"] = names.get(row.pop("therapist")) or "人员名称受限"
    return A.no_store(dict(rows=rows))
