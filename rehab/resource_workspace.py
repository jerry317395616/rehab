"""Scoped room and equipment workspace. Resource occupancy never contains patient details."""

from contextvars import ContextVar
from datetime import datetime, timedelta

import frappe
from frappe.utils import getdate, now_datetime
from rehab import charge_access as A, department_mapping as mapping, room_policy as policy
from rehab import medical_departments, medical_staff
from rehab.resource_console import RESOURCE, get_options
from rehab.screening_api import atomic

AREA = "Rehab Treatment Area"
AREA_FIELDS = ("company", "department", "area_name", "display_label", "enabled", "notes")
EDITING = ContextVar("rehab_resource_area", default=None)


def access():
    from rehab.personnel_directory import get_console_application

    A.require(RESOURCE, "read")
    if not any(
        (item.get("target") or {}).get("name") == RESOURCE
        for m in get_console_application()["modules"]
        for item in m["items"]
    ):
        A.fail("没有治疗资源管理权限。", frappe.PermissionError)
    return medical_staff.department_lead_scope()


def check_scope(company, department, scope):
    if scope is not None and scope != (company, department):
        A.fail("只能查看本人所属机构及科室的治疗资源。", frappe.PermissionError)
    A.checked("Company", company)
    A.checked("Medical Department", department)


def can_area():
    from rehab.permissions import is_manager

    return (
        (is_manager() or "康复系统管理员" in A.roles())
        and all(A.can(RESOURCE, right) for right in ("create", "write"))
        and A.can(AREA, "read")
        and set(AREA_FIELDS).issubset(A.fields(AREA, AREA_FIELDS))
    )


def editing_area(doc):
    return doc.doctype == AREA and EDITING.get() is doc and can_area()


def directories(scope):
    opts = get_options()
    companies = [r.name for r in A.query("Company", fields=["name"], order_by="name", limit=None)]
    departments = [
        r.name for r in A.query("Medical Department", fields=["name"], order_by="name", limit=None)
    ]
    if scope is not None:
        companies = [c for c in companies if scope and c == scope[0]]
        departments = [d for d in departments if scope and d == scope[1]]
    enabled = [d for d in departments if medical_departments.enabled(d)]
    choices = {}
    for company in companies:
        allowed = (
            set(mapping.active_query(company).run(pluck=True))
            if mapping.configured(company)
            else None
        )
        choices[company] = [d for d in enabled if allowed is None or d in allowed]
    area_fields = A.fields(AREA, AREA_FIELDS)
    can_read_area = A.can(AREA, "read") and set(AREA_FIELDS[:-1]).issubset(area_fields)
    area_rows = []
    if can_read_area and companies and departments:
        area_rows = A.query(
            AREA,
            fields=["name", "modified", *area_fields],
            filters=dict(company=["in", companies], department=["in", departments]),
            order_by="area_name,name",
            limit=None,
        )
    return dict(
        **opts,
        companies=companies,
        departments=departments,
        choices=choices,
        areas=area_rows,
        can_read_area=can_read_area,
        can_area=can_area(),
        can_projects=A.can("Therapy Type", "read"),
        kinds=policy.KINDS,
        scope_notice=medical_staff.LEAD_PROFILE_NOTICE if scope == () else "",
    )


@frappe.whitelist(methods=["GET"])
def projects(company, department):
    from rehab.roster_board import catalog

    check_scope(A.text(company), A.text(department), access())
    return A.no_store([dict(value=k, label=v) for k, v in catalog(company, department).items()])


def active_count(name, kind, lock=False):
    field = "area" if kind == "area" else "room"
    rows = frappe.db.sql(
        f"select name from `tabRehab Treatment Task` where {field}=%s and status in ('Scheduled','Accepted')"
        + (" for update nowait" if lock else ""),
        (name,),
    )
    return len(rows)


@frappe.whitelist(methods=["GET"])
def impact(name, kind="room"):
    scope = access()
    if kind == "area":
        if not can_area():
            A.fail("缺少区域维护权限。", frappe.PermissionError)
        doc = A.checked(AREA, name)
    else:
        from rehab.resource_console import checked_room

        doc = checked_room(name, "write")
    check_scope(doc.company, doc.department, scope)
    filters = {
        ("area" if kind == "area" else "room"): doc.name,
        "status": ["in", ["Scheduled", "Accepted"]],
    }
    reasons = []
    if active_count(doc.name, kind):
        reasons.append("仍有未关闭治疗任务，请先处理相关预约或任务。")
    if kind == "area" and frappe.db.exists(RESOURCE, dict(area=doc.name, enabled=1)):
        reasons.append("区域内还有启用的场地或设备，请先调整归属或停用资源。")
    counts = None
    if A.can("Rehab Treatment Task", "read") and (set(filters) | {"starts_at"}).issubset(
        A.fields("Rehab Treatment Task", [*filters, "starts_at"])
    ):
        rows = A.query("Rehab Treatment Task", fields=["starts_at"], filters=filters, limit=None)
        now = now_datetime()
        counts = dict(
            tasks=len(rows), future=sum(1 for r in rows if r.starts_at and r.starts_at >= now)
        )
    return A.no_store(dict(blocked=reasons, counts=counts))


@frappe.whitelist(methods=["POST"])
@atomic
def save_area(data):
    scope = access()
    if not can_area():
        A.fail("缺少区域维护权限。", frappe.PermissionError)
    data = A.payload(data, {"name", "modified", "values"})
    values = A.payload(data.get("values"), AREA_FIELDS)
    if data.get("name"):
        doc = A.checked(AREA, data["name"], lock=True)
        A.version(doc, data.get("modified"))
        if any(f in values and doc.get(f) != values[f] for f in ("company", "department")):
            A.fail("已有区域不能跨机构或科室调整。")
    else:
        doc = frappe.new_doc(AREA)
        doc.enabled = 1
    before = doc.enabled
    for field, value in values.items():
        doc.set(
            field,
            A.switch(value)
            if field == "enabled"
            else A.text(value, 500 if field == "notes" else 140, empty=field == "notes"),
        )
    if not all(doc.get(f) for f in AREA_FIELDS[:4]):
        A.fail("请完整填写区域名称、大屏名称、机构及科室。")
    check_scope(doc.company, doc.department, scope)
    mapping.lock_company(doc.company)
    if doc.enabled:
        mapping.assert_scope(doc.company, doc.department)
    if not doc.is_new() and before and not doc.enabled:
        if frappe.db.get_value(
            RESOURCE, dict(area=doc.name, enabled=1), "name", for_update=True
        ) or active_count(doc.name, "area", True):
            A.fail("该区域仍有启用资源或未关闭任务，暂不能停用。")
    if frappe.db.get_value(
        AREA,
        dict(
            company=doc.company,
            department=doc.department,
            area_name=doc.area_name,
            name=["!=", doc.name or ""],
        ),
        "name",
        for_update=True,
    ):
        A.fail("本科室已有同名治疗区域。")
    token = EDITING.set(doc)
    try:
        # An explicit, field-limited business write. Do not grant native Area rights.
        doc.save(ignore_permissions=True)
        A.audit(doc, "维护治疗区域")
    finally:
        EDITING.reset(token)
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))


def _details(events):
    from rehab.team_console import labels

    fields = ["therapy_type", "assigned_to"]
    dt = "Rehab Treatment Task"
    if not events or not A.can(dt, "read") or not set(fields).issubset(A.fields(dt, fields)):
        return {}
    ids = list({e.task_key for e in events})
    tasks = A.query(dt, fields=["name", *fields], filters={"name": ["in", ids]}, limit=None)
    names = labels({r.assigned_to for r in tasks if r.assigned_to})
    types = set()
    if A.can("Therapy Type", "read") and tasks:
        types = {
            r.name
            for r in A.query(
                "Therapy Type",
                fields=["name"],
                filters=dict(name=["in", list({t.therapy_type for t in tasks})]),
                limit=None,
            )
        }
    return {
        t.name: dict(
            therapist=names.get(t.assigned_to),
            project=t.therapy_type if t.therapy_type in types else None,
        )
        for t in tasks
    }


def calendar(rows, start, end, now):
    from rehab.execution_history import occupancy

    keys = [r.name for r in rows]
    events = occupancy([], [], keys, start, end, resource_projection=True) if rows else []
    details = _details(events)
    result = {r.name: [] for r in rows}
    for e in events:
        key = e.get("room") or e.get("equipment")
        if key not in result:
            continue
        result[key].append(
            dict(
                slot_key=str(len(result[key])),
                start=e.starts_at,
                end=e.ends_at,
                treatment_end=e.treatment_end,
                running=bool(e.open),
                **details.get(e.task_key, {}),
            )
        )
    return result


def state(row, events, config, options, now, areas):
    from rehab.equipment_console import health
    from rehab.service_unit_capacity import periods, unit

    issues = []
    if not row.enabled:
        issues.append("资源已停用。")
    if row.department not in options["choices"].get(row.company, []):
        issues.append("医疗科室未启用或未关联本机构。")
    if row.get("area") and row.area in areas and not areas[row.area].enabled:
        issues.append("所属区域已停用。")
    room = row.resource_type == "Room"
    limit = config.get("capacity", 1)
    in_use = sum(1 for e in events if e["running"] or e["start"] <= now < e["end"])
    remaining = max(0, limit - in_use)
    if room:
        if config.get("hidden"):
            issues.append("部分适用项目无权查看，请由授权人员核对。")
        if not config.get("bookable", 1):
            issues.append("已暂停预约。")
        if not policy.open_during(config, now, now + timedelta(seconds=1)):
            issues.append("当前不在开放时间内。")
        if row.get("native_service_unit"):
            messages = list(frappe.local.message_log or [])
            try:
                _, native = unit(row.native_service_unit, row.company)
                use = periods(row.native_service_unit, now, now + timedelta(seconds=1))
                remaining = max(0, min(remaining, native - sum(1 for a, b in use if a <= now < b)))
                if not remaining and in_use < limit:
                    issues.append("共享医疗服务单元当前容量已满。")
            except frappe.ValidationError:
                issues.append("关联医疗服务单元需要核验。")
            finally:
                frappe.local.message_log = messages
    elif row.enabled:
        health_info = health(frappe.get_doc(RESOURCE, row.name))
        if health_info["state"] != "normal":
            issues.extend(health_info["reasons"] or ["请核对设备运行状态。"])
    status = "停用" if not row.enabled else "受限" if issues else "使用中" if in_use else "空闲"
    row.update(
        state=status,
        reasons=issues,
        capacity=limit,
        remaining=0 if issues else remaining,
        today_count=sum(e["start"].date() == now.date() for e in events),
        profile=config,
    )


@frappe.whitelist(methods=["GET"])
def board(date=None, days=1):
    scope = access()
    options = directories(scope)
    now = now_datetime()
    start = datetime.combine(getdate(A.text(date, 10)) if date else now.date(), datetime.min.time())
    if A.integer(days, 1, 7) not in (1, 7) or abs((start.date() - now.date()).days) > 366:
        A.fail("请选择一年内的一天或连续七天。")
    end = start + timedelta(days=int(days))
    fields = A.fields(
        RESOURCE,
        [
            "resource_type",
            "resource_name",
            "display_label",
            "company",
            "department",
            "area",
            "enabled",
            "native_service_unit",
            "portable",
            "equipment_model",
            "equipment_identifier",
        ],
    )
    if not {"resource_type", "resource_name", "company", "department", "enabled"}.issubset(fields):
        A.fail("缺少资源名称、状态或机构科室的读取权限。", frappe.PermissionError)
    rows = []
    if options["companies"] and options["departments"]:
        rows = A.query(
            RESOURCE,
            filters=dict(
                company=["in", options["companies"]], department=["in", options["departments"]]
            ),
            fields=["name", "modified", *fields],
            order_by="resource_name,name",
            limit=None,
        )
    profiles = policy.profiles([r.name for r in rows if r.resource_type == "Room"])
    areas = {a.name: a for a in options["areas"]}
    events = calendar(rows, start, end, now)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    current = (
        events if start <= now < end else calendar(rows, today, today + timedelta(days=1), now)
    )
    project_ids = {p for config in profiles.values() for p in config.get("projects", [])}
    visible = set()
    if project_ids and options["can_projects"]:
        visible = {
            p.name
            for p in A.query(
                "Therapy Type",
                fields=["name"],
                filters={"name": ["in", list(project_ids)]},
                limit=None,
            )
        }
    for row in rows:
        config = profiles.get(row.name, {})
        hidden = set(config.get("projects", [])) - visible
        if hidden:
            config.update(projects=[p for p in config["projects"] if p in visible], hidden=True)
        state(row, current[row.name], config, options, now, areas)
        row.events = [e for e in events[row.name] if e["start"] < end and e["end"] > start]
        row.can_edit = bool(
            row.resource_type == "Room"
            and not hidden
            and A.can(RESOURCE, "write", frappe.get_lazy_doc(RESOURCE, row.name))
        )
        if row.get("area") and row.area not in areas:
            row.can_edit = False
        if row.get("area") not in areas:
            row.pop("area", None)
        if "native_service_unit" not in options["link_fields"]:
            if row.get("native_service_unit"):
                row.can_edit = False
            row.pop("native_service_unit", None)
    return A.no_store(
        dict(
            options=options,
            rows=rows,
            today=str(now.date()),
            date=str(start.date()),
            now=str(now),
            timezone=frappe.utils.get_system_timezone(),
        )
    )


@frappe.whitelist(methods=["GET"])
def applicable(name):
    """Explain project compatibility without disclosing unapproved devices or patients."""
    from collections import Counter
    from rehab.roster_board import catalog
    from rehab.project_equipment import resource_categories
    from rehab.equipment_console import health

    scope = access()
    doc = A.checked(RESOURCE, name)
    check_scope(doc.company, doc.department, scope)
    unit = catalog(doc.company, doc.department)
    match = policy.policy(doc.name).get("projects")
    if match:
        unit = {k: v for k, v in unit.items() if k in match}
    fields = [
        "rehab_requires_equipment",
        "rehab_equipment_mode",
        "rehab_equipment_count",
        "rehab_equipment_types",
    ]
    if not (
        set(fields).issubset(A.fields("Therapy Type", fields))
        and {"quantity", "equipment_type"}.issubset(
            A.fields(
                "Rehab Therapy Equipment Type",
                ["quantity", "equipment_type"],
                parent="Therapy Type",
            )
        )
    ):
        A.fail("无权查看项目设备要求。", frappe.PermissionError)
    device = doc.resource_type == "Equipment"
    candidates = (
        [doc]
        if device
        else [
            frappe.get_doc(RESOURCE, r.name)
            for r in A.query(
                RESOURCE,
                fields=["name"],
                filters=dict(
                    company=doc.company,
                    department=doc.department,
                    resource_type="Equipment",
                    enabled=1,
                ),
                limit=None,
            )
        ]
    )
    if not device:
        candidates = [
            r
            for r in candidates
            if (not r.area or r.area == doc.area or r.portable) and health(r)["state"] == "normal"
        ]
    counts = Counter(resource_categories(candidates).values())
    result = []
    for key, label in unit.items():
        project = frappe.get_doc("Therapy Type", key)
        types = project.get("rehab_equipment_types") or []
        needs = [(t.equipment_type, t.quantity or 1) for t in types]
        if device and needs and not any(t in counts for t, _ in needs):
            continue
        rule = "无需设备"
        if project.rehab_requires_equipment:
            if needs:
                every = project.rehab_equipment_mode == "All"
                enough = (all if every else any)(counts[t] >= n for t, n in needs)
            else:
                enough = len(candidates) >= (project.get("rehab_equipment_count") or 1)
            rule = (
                "需配套设备"
                if device
                else "设备配置满足"
                if enough
                else "请核对设备类型、数量和运行状态"
            )
        elif device:
            rule = "设备选用"
        result.append(dict(label=label, rule=rule))
    return A.no_store(result)
