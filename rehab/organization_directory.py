"""Institution workspace. Enforce native Company, HR and medical-source visibility separately."""

import json
from collections import defaultdict, Counter
from datetime import date
import frappe
from frappe.utils import today
from rehab import organization_profiles as P, charge_access as A, department_directory as D
from rehab.console import console_companies as C
from rehab.console.console_role_permissions import digest


def manager():
    return D.admin() or "System Manager" in A.roles()


def permitted():
    C.access(require_read=True)
    if not manager():
        A.fail("需要机构管理权限。", frappe.PermissionError)


def source(names):
    """Use the same visible departments, mappings and in-service employees as the department page."""
    nodes = []
    caps = {}
    try:
        nodes = [n for n in D._nodes() if n.get("company") in names]
        caps = D._decorate(nodes)
        caps["can_create"] = D.native.access()[0]["can_create"]
        caps["can_clinical"] = D.admin() and A.can("Healthcare Practitioner", "read")
    except frappe.PermissionError:
        return {}, {}, {}
    groups = defaultdict(list)
    for n in nodes:
        groups[n.company].append(n)
    staff = D._employees(nodes, {}) if D.allowed_staff() and D.admin() else None
    counts = Counter(e.company for e in staff) if staff is not None else {}
    return groups, counts, dict(**caps, staff_available=staff is not None)


def checks(company, native, profile, settings, departments, people, medical):
    result = []

    def check(tab, label):
        result.append(dict(tab=tab, label=label))

    if not profile.get("category"):
        check("medical", "未选择医疗机构类别")
    if not profile.get("director"):
        check("basic", "未填写机构负责人")
    if not profile.get("address"):
        check("basic", "未填写机构地址")
    if "phone_no" in native and not native.get("phone_no"):
        check("basic", "未填写联系电话")
    if profile.get("category") in (
        "综合医院",
        "康复医院",
        "专科医院",
        "社区卫生服务中心",
        "门诊部",
        "诊所",
    ):
        if not profile.get("license_no"):
            check("medical", "未登记执业许可证号")
        if not profile.get("valid_until"):
            check("medical", "未登记许可证有效期")
    if profile.get("valid_until"):
        days = (date.fromisoformat(profile["valid_until"]) - date.fromisoformat(today())).days
        if days < 0:
            check("medical", "执业许可证已到期，请核实")
        elif days <= settings["expiry_days"]:
            check("medical", f"执业许可证将在 {days} 天内到期")
    if departments is not None:
        if not departments:
            check("departments", "未查到启用的部门")
        issues = Counter(label for n in departments for label in n["profile"].get("issues", []))
        for label, count in issues.items():
            check("departments", f"{count} 个部门{label}")
    if people == 0:
        check("people", "未查到在职人员")
    if medical is not None:
        if not medical:
            check("departments", "未关联启用的医疗科室")
        if settings["default_medical"] and settings["default_medical"] not in medical:
            check("business", "推荐科室已停用或不可见")
    return result


def describe(row, info, groups, counts, caps):
    company = row["name"]
    depts = [n for n in groups.get(company, []) if not n.get("disabled")] if caps else None
    staff = counts.get(company, 0) if caps.get("staff_available") else None
    medical = (
        sorted({m for n in depts for m in n["profile"].get("medical", [])})
        if caps.get("can_read_map")
        else None
    )
    profile, settings = info["profile"], info["settings"]
    issues = checks(company, row, profile, settings, depts, staff, medical)
    return dict(
        code=info["code"],
        category=profile.get("category"),
        director=profile.get("director"),
        enabled=settings["enabled"],
        staff=staff,
        departments=len(depts) if depts is not None else None,
        medical=medical,
        checks=issues,
    )


def catalog(
    permissions, fields, current, size, sort_field, direction, text, is_group, enabled, selected
):
    permitted()
    if enabled not in (None, "", "0", "1", 0, 1, "issues"):
        A.fail("无效的机构状态。")
    visible = C.query(
        fields=list(
            dict.fromkeys(
                fields + (["phone_no"] if "phone_no" in permissions["read_fields"] else [])
            )
        ),
        order_by=f"{sort_field} {direction}, name asc",
        limit=None,
    )
    names = {r.name for r in visible}
    if selected and selected not in names:
        A.fail("无权查看所选机构。", frappe.PermissionError)

    def ext(dt, field):
        return (
            {
                r.company: (r.name, json.loads(r.get(field)))
                for r in frappe.get_all(
                    dt, filters={"company": ["in", list(names)]}, fields=["name", "company", field]
                )
            }
            if names
            else {}
        )

    profiles = ext(P.PROFILE, "profile_json")
    settings = ext(P.SETTINGS, "settings_json")
    groups, counts, caps = source(names)
    options = []
    results = []
    mapped = set()
    for row in visible:
        code, profile = profiles.get(row.name, ("", {}))
        info = dict(
            code=code,
            profile=profile,
            settings={**P.DEFAULTS, **settings.get(row.name, ("", {}))[1]},
        )
        row["summary"] = summary = describe(row, info, groups, counts, caps)
        mapped.update(summary["medical"] or [])
        row.pop("phone_no", None)
        if row.get("parent_company") not in names:
            row.pop("parent_company", None)
        options.append(
            dict(
                name=row.name, parent=row.get("parent_company"), departments=summary["departments"]
            )
        )
        if selected and selected != row.name:
            continue
        if is_group not in (None, "") and int(row.is_group or 0) != int(is_group):
            continue
        if enabled == "issues" and not summary["checks"]:
            continue
        if enabled not in (None, "", "issues") and int(enabled) != summary["enabled"]:
            continue
        if text and not any(
            text.casefold() in (v or "").casefold()
            for v in [
                row.name,
                row.get("company_name"),
                row.get("abbr"),
                code,
                profile.get("director"),
            ]
        ):
            continue
        results.append(row)
    rows = results[(current - 1) * size : current * size]
    for row in rows:
        row.can_edit = permissions["can_edit"] and bool(
            frappe.get_lazy_doc("Company", row.name).has_permission("write")
        )
    return A.no_store(
        dict(
            data=rows,
            total=len(results),
            success=True,
            organizations=options,
            totals=dict(
                count=len(names),
                departments=sum(o["departments"] or 0 for o in options) if caps else None,
                staff=sum(counts.get(n, 0) for n in names) if caps.get("staff_available") else None,
                medical=len(mapped) if caps.get("can_read_map") else None,
                issues=sum(bool(r["summary"]["checks"]) for r in visible),
            ),
        )
    )


def version(doc, info):
    return digest(
        [
            doc.get("name"),
            str(doc.get("modified")),
            info["revision"],
            info["profile"],
            info["settings"],
        ]
    )


def detail(company):
    name = company["name"]
    info = P.snapshot(name)
    groups, counts, caps = source({name})
    summary = describe(company, info, groups, counts, caps)
    payload = dict(
        **summary,
        profile=info["profile"],
        settings=info["settings"],
        caps=caps,
        nodes=groups.get(name, []),
        version=version(company, info),
    )
    if not caps.get("can_read_map") or info["settings"]["default_medical"] not in (
        summary["medical"] or []
    ):
        payload["settings"] = {**info["settings"], "default_medical": ""}
    return payload


@frappe.whitelist(methods=["GET"])
def people(company, current=1, keyword="", view="employees"):
    permitted()
    company = C.checked_company(company).name
    if not D.admin() or not D.allowed_staff():
        A.fail("无权查看机构人员。", frappe.PermissionError)
    page = A.integer(current, 1, 100000)
    if view == "clinical":
        from frappe.query_builder.terms import NamedParameterWrapper
        from rehab import personnel_directory as directory

        rights = directory._read_rights()
        if not rights["can_read_practitioner"]:
            A.fail("缺少医务人员读取权限。", frappe.PermissionError)
        params = NamedParameterWrapper()
        sql = directory._directory_sql(*directory._queries(rights, params))
        args = params.get_parameters()
        args.update(org=company, offset=(page - 1) * 20)
        where = " FROM people WHERE practitioner IS NOT NULL AND company=%(org)s AND practitioner_status='Active' "
        if keyword:
            args["keyword"] = A.like(keyword, 80)
            where += "AND (practitioner_name LIKE %(keyword)s OR practitioner LIKE %(keyword)s)"
        total = frappe.db.sql(sql + "SELECT COUNT(*)" + where, args)[0][0]
        rows = frappe.db.sql(
            sql
            + "SELECT practitioner AS name,practitioner_name AS employee_name,kind AS designation,employee_number,department,medical_department"
            + where
            + " ORDER BY practitioner LIMIT 20 OFFSET %(offset)s",
            args,
            as_dict=True,
        )
        return A.no_store(dict(data=rows, total=int(total)))
    if view != "employees":
        A.fail("未知人员类型。")
    rows = D._employees([], {}, company=company, keyword=A.text(keyword, 80, empty=True))
    return A.no_store(dict(total=len(rows), data=rows[(page - 1) * 20 : page * 20]))


@frappe.whitelist(methods=["GET"])
def history(company, current=1):
    permitted()
    C.checked_company(company)
    rights, _ = C.access(require_read=True)
    page = A.integer(current, 1, 100000)
    code = P.snapshot(company)["code"]
    if not code:
        return A.no_store(dict(data=[], total=0))
    filters = {"org_code": code}
    rows = frappe.get_all(
        P.CHANGE,
        filters=filters,
        fields=["name", "operation", "change_reason", "creation", "owner", "diff_json"],
        order_by="creation desc,name desc",
        limit_start=(page - 1) * 20,
        limit_page_length=20,
    )
    allowed = set(rights["read_fields"]) - {
        f.fieldname for f in frappe.get_meta("Company").get_masked_fields()
    }
    for row in rows:
        changes = json.loads(row.pop("diff_json"))
        row["changes"] = [
            dict(**change, label=P.LABELS[change["key"]])
            for change in changes
            if change["key"] in P.LABELS
            and (change["key"] not in P.NATIVE or change["key"] in allowed)
            and (change["key"] != "default_medical" or D.can_link())
        ]
    return A.no_store(dict(data=rows, total=frappe.db.count(P.CHANGE, filters)))
