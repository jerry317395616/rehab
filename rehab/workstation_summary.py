"""On-demand, non-identifying handoff counts for the current operator's console."""

from datetime import timedelta

import frappe
from frappe.utils import cint, get_system_timezone, now_datetime

from rehab import charge_access as access, console_menu as menu
from rehab.function_access import business_whitelist
from rehab.role_catalog import BILLING, BOOKING, JOBS, LEAD, PHYSICIAN, THERAPIST, workstation_jobs

ADMIN = "康复系统管理员"


def _jobs():
    roles = access.roles()
    if frappe.session.user == "Administrator" or ADMIN in roles:
        return (ADMIN,)
    return workstation_jobs(roles)


def _checks(jobs, has_doctor=False):
    if ADMIN in jobs:
        return [
            dict(
                name="患者自动关联收费客户",
                ready=bool(
                    cint(frappe.db.get_single_value("Healthcare Settings", "link_customer_to_patient"))
                ),
                action="如需自动关联，请核对医疗设置。已有患者需逐一核对收费客户。",
            ),
            dict(
                name="默认销售价目表",
                ready=bool(frappe.db.get_single_value("Selling Settings", "selling_price_list")),
                action="请在销售设置核对默认价目表和有效价格。",
            ),
        ]
    if PHYSICIAN in jobs:
        from rehab.patient_course_console import _plan_permissions

        missing = _plan_permissions(True)["plan_missing_permissions"]
        labels = {"read": "读取", "create": "新建", "submit": "提交"}
        return [
            dict(
                name="本人接诊医师档案",
                ready=has_doctor,
                action="请核对人员管理中的登录账号、医师身份和启用状态。",
            ),
            dict(
                name="提交门诊接诊",
                ready=bool(access.can("Patient Encounter", "submit")),
                action="请联系医院管理员核对 Patient Encounter 的提交权限。",
            ),
            dict(
                name="生成治疗计划",
                ready=not missing,
                action="请联系医院管理员核对 Therapy Plan 的"
                + "、".join(labels[r] for r in missing)
                + "权限。"
                if missing
                else "",
            ),
        ]
    return []


@business_whitelist(methods=["GET"])
def get_summary():
    from rehab import (
        assessment_workbench_api,
        booking_console,
        dispatch_console,
        doctor_workstation,
        execution_charging,
        medical_staff,
        patient_visit_console,
        personnel_directory,
        roster_console,
        therapist_console,
    )

    access.staff()
    jobs = _jobs()
    if not jobs:
        access.fail("当前账号未分配康复工作岗位。", frappe.PermissionError)
    app = personnel_directory.get_console_application()
    targets = {}
    for module in app["modules"]:
        if module["name"] == "Rehab":
            for item in module["items"]:
                target = item.get("target") or {}
                targets[(target.get("type"), target.get("name"))] = item["id"]
    instant = now_datetime()
    today = str(instant.date())
    cards = []

    def add(key, target, read, restricted=False):
        if target not in targets:
            return
        # Use each business query's own permission and row filtering. Return only its count.
        messages = list(frappe.local.message_log or [])
        try:
            counts, state = (None, "restricted") if restricted else (read(), "ok")
        except frappe.PermissionError:
            counts, state = None, "restricted"
        except (frappe.ValidationError, frappe.DoesNotExistError):
            counts, state = None, "unavailable"
        finally:
            frappe.local.message_log = messages
        for name in key if isinstance(key, tuple) else (key,):
            count = counts[name] if isinstance(counts, dict) else counts
            cards.append(
                dict(
                    key=name, item_id=targets[target], count=int(count) if state == "ok" else None, state=state
                )
            )

    has_doctor = False
    if PHYSICIAN in jobs and menu.DOCTOR_WORKSTATION in targets:
        has_doctor = bool(doctor_workstation.identities())
        if has_doctor:
            add(
                "myVisits",
                menu.DOCTOR_WORKSTATION,
                lambda: doctor_workstation.get_patient_choices(
                    view="today", scope="mine", kind="outpatient", page_size=1
                )["total"],
            )
        else:
            cards.append(
                dict(key="myVisits", item_id=targets[menu.DOCTOR_WORKSTATION], count=None, state="unavailable")
            )
    if BOOKING in jobs or ADMIN in jobs:
        target = next((t for t in menu.INTAKE_VISITS if t in targets), None)
        add(
            "visits",
            target,
            lambda: patient_visit_console.get_visits(view="today", kind="outpatient", page_size=1)["total"],
        )
    missing_lead = LEAD in jobs and medical_staff.department_lead_scope() == ()
    if LEAD in jobs or ADMIN in jobs:
        add(("dispatch", "returned"), menu.DISPATCH, dispatch_console._handoff_counts, missing_lead)
        add("plans", menu.ROSTER_PLAN, lambda: roster_console.get_plans(page_size=1)["total"], missing_lead)
    if BOOKING in jobs or ADMIN in jobs:
        add("booking", menu.TREATMENT_BOOKING, lambda: booking_console.pending_orders(page_size=1)["total"])
    if THERAPIST in jobs:
        add(("tasks", "Review"), menu.THERAPIST_STATION, lambda: therapist_console._daily_counts(today))
        add("assess", menu.ASSESSMENT, assessment_workbench_api._my_pending_count)
    if BILLING in jobs or ADMIN in jobs:
        add("pending", menu.CHARGING, execution_charging._handoff_total)
        for state in ("Draft", "Unpaid", "PartlyPaid"):
            add(state, menu.CHARGING, lambda state=state: execution_charging._handoff_total(state))

    checks = _checks(jobs, has_doctor)
    if missing_lead:
        checks.append(dict(name="负责人机构与科室", ready=False, action=medical_staff.LEAD_PROFILE_NOTICE))
    if BILLING in jobs and any(c["key"] == "pending" and c["state"] == "restricted" for c in cards):
        checks.append(
            dict(
                name="收费授权",
                ready=False,
                action="请联系医院管理员核对收费机构的用户权限和收费来源的读取权限。",
            )
        )
    return access.no_store(
        dict(
            jobs=[JOBS[job] for job in jobs],
            can_view_operations=_operations_enabled(),
            can_view_order_quality=any(c["key"] == "dispatch" and c["state"] == "ok" for c in cards),
            cards=cards,
            checks=checks,
            as_of=str(instant)[:16],
            timezone=get_system_timezone(),
        )
    )


def _operations_enabled():
    from rehab import operations_v13_store as store

    return bool(
        not frappe.conf.get("rehab_v13_frontend_disabled")
        and store.enabled("09/01")
        and frappe.db.table_exists(store.RECORD)
    )


def _operations_scope():
    from rehab.medical_staff import LEAD_PROFILE_NOTICE, department_lead_scope

    access.staff()
    if not _jobs() or not _operations_enabled():
        access.fail("请联系管理员核对运营统计专项授权。", frappe.PermissionError)
    scope = department_lead_scope()
    if scope == ():
        access.fail(LEAD_PROFILE_NOTICE, frappe.PermissionError)
    return scope


@business_whitelist(methods=["GET"])
def operations_options():
    from rehab import operations_v13_store as store

    scope = _operations_scope()

    def choices(doctype, index):
        # Restrict the existing native list in one query rather than fetch grants once per row.
        user = frappe.session.user
        grants = frappe.get_all(
            "User Permission", filters={"user": user, "allow": doctype},
            fields=["for_value", "applicable_for"], limit_page_length=2001,
        )
        if len(grants) > 2000:
            store.deny("授权范围超出在线查询上限，请核对用户权限。")
        allowed = {r.for_value for r in grants if not r.applicable_for or r.applicable_for == store.RECORD}
        filters = {"name": ["in", sorted(allowed)]} if allowed else {}
        if scope:
            if allowed and scope[index] not in allowed:
                return []
            filters = {"name": scope[index]}
        names = frappe.get_list(doctype, filters=filters, pluck="name", order_by="name", limit_page_length=2001)
        if len(names) > 2000:
            access.fail("可选机构或科室超过在线范围。")
        return names

    return access.no_store(dict(
        companies=choices("Company", 0), departments=choices("Medical Department", 1),
        can_review_department=bool({LEAD, ADMIN}.intersection(_jobs())),
        today=str(now_datetime().date()), timezone=get_system_timezone(),
    ))


@business_whitelist(methods=["GET"])
def get_operations(company, department="", days=7):
    from rehab import operations_v13_metrics as metrics, operations_v13_store as store

    scope = _operations_scope()
    company, department = access.text(company), access.text(department, empty=True)
    if scope:
        if company != scope[0] or (department and department != scope[1]):
            store.deny("仅可查看本机构和本科室的运营统计。")
        department = scope[1]
    store.scope("09/01", company, department)
    if str(days) not in {"7", "14", "30"}:
        access.fail("请选择近 7 天、14 天或 30 天。")
    instant = now_datetime()
    end = instant.date()
    start = end - timedelta(days=int(days) - 1)
    # Reuse the live task, visit, episode and department checks. Do not transmit source identifiers.
    stats = metrics.summarize(metrics.actual(company, department, str(start), str(end)))
    dates = [str(start + timedelta(days=i)) for i in range(int(days))]
    return access.no_store(dict(
        company=company, department=department, start=str(start), end=str(end),
        as_of=str(instant)[:16], timezone=get_system_timezone(),
        patients=stats["patients"], encounters=stats["encounters"], executions=stats["executions"],
        outpatient=stats["settings"].get("门诊", 0), inpatient=stats["settings"].get("住院", 0),
        trend=[dict(date=date, count=stats["days"].get(date, 0)) for date in dates],
    ))
