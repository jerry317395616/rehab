"""Permission-scoped treatment directory, order and resource diagnostics."""

from collections import Counter, defaultdict
from datetime import timedelta
import json
import frappe
from frappe.utils import get_datetime, now_datetime, today
from rehab import (
    therapy_catalog as T,
    charge_access as A,
    charge_workspace as W,
    charge_price_api as P,
)
from rehab import booking_settings as B, roster_absence
from rehab.order_classification import treatment_filters
from rehab.order_item_charges import FIELDS as CHARGES, CHILD

SHIFT = "Rehab Staff Shift"
TEAM = "Rehab Therapy Team"
RESOURCE = "Rehab Resource"
TASK = "Rehab Treatment Task"
PLAN = "Rehab Staff Roster Plan"
RATE = ["item_code", "price_list", "currency", "uom", "price_list_rate", "valid_from", "valid_upto"]


def booking_access(right):
    names = [f.fieldname for f in frappe.get_meta("Rehab Fixed Slot").fields]
    return set(A.fields(T.TYPE, B.SETTINGS, right)) == set(B.SETTINGS) and set(
        A.fields("Rehab Fixed Slot", names, right, parent=T.TYPE)
    ) == set(names)


def options():
    return dict(
        center=True,
        site_date=today(),
        can_export=A.can(T.TYPE, "export"),
        can_update=A.can(T.TYPE, "write"),
        can_manage_booking=booking_access("read") and booking_access("write"),
        can_preview_prices=W.readable("Item Price", RATE) and A.can("Price List", "read"),
    )


def quote(names, book, on):
    names = sorted(set(names))
    if not names:
        return {}
    accessible = W.readable(W.ORDER, ["disabled", "use_direct_charges", "charge_items"]) and set(
        CHARGES
    ) <= set(A.fields(CHILD, CHARGES, parent=W.ORDER))
    if not accessible:
        return {}
    fields = A.fields(W.ORDER, ["item_name", "default_sessions", "order_term"])
    orders = A.query(
        W.ORDER,
        fields=["name", "disabled", "use_direct_charges", *fields],
        filters=dict(name=["in", names]),
        limit=None,
    )
    available = {
        r.name
        for r in A.query(
            W.ORDER,
            fields=["name"],
            filters=treatment_filters() & frappe.qb.DocType(W.ORDER).name.isin(names),
            limit=None,
        )
    }
    lines = defaultdict(list)
    flags = {}
    direct = [o.name for o in orders if o.use_direct_charges]
    if direct:
        for row in frappe.get_all(
            CHILD,
            fields=["parent", *CHARGES],
            filters={
                "parenttype": W.ORDER,
                "parentfield": "charge_items",
                "parent": ["in", direct],
                "enabled": 1,
            },
            order_by="idx",
        ):
            lines[row.parent].append({k: row.get(k) for k in CHARGES})
    for o in orders:
        flags[o.name] = dict(
            label=o.get("item_name") or o.name,
            lines=[],
            usable=o.name in available,
            restricted=False,
            scheme=not o.use_direct_charges,
        )
    codes = list({r["item_code"] for rows in lines.values() for r in rows})
    items = {}
    price_access = W.readable("Item Price", RATE)
    if codes and W.readable("Item", ["stock_uom", "disabled"]):
        rows = A.query(
            "Item",
            fields=["name", "stock_uom", "disabled", *A.fields("Item", ["item_name"])],
            filters=dict(name=["in", codes]),
            limit=None,
        )
        W.decorate(rows, book if price_access else "", on, include_links=False)
        items = {r.name: r for r in rows}
    for name, rows in lines.items():
        for row in rows:
            item = items.get(row["item_code"])
            if not item:
                flags[name]["restricted"] = True
                continue
            price = item.get("price") or {}
            issue = (
                "收费项目已停用"
                if item.disabled
                else "单位不符"
                if item.stock_uom != row["uom"]
                else "数量异常"
                if float(row["default_qty"] or 0) <= 0
                else "未见基本单位价格"
                if item.get("no_record")
                else W.PERIODS.get(price.get("period"), "无有效价格")
                if price and price["status"] != "priced"
                else ""
            )
            flags[name]["lines"].append(
                dict(
                    **row,
                    label=item.get("item_name") or item.name,
                    price=price,
                    issue=issue,
                    price_access=price_access,
                )
            )
    return flags


@frappe.whitelist(methods=["GET"])
def quotation(orders, price_list="", on_date=""):
    A.require(T.TYPE, "read")
    if isinstance(orders, str):
        orders = frappe.parse_json(orders)
    if not isinstance(orders, list) or len(orders) > 100:
        A.fail("请核对关联医嘱。")
    return A.no_store(quote([A.text(k) for k in orders], price_list, P.day(on_date, today())))


def query(dt, fields, filters, **kwargs):
    if not W.readable(dt, set(fields) | set(filters)):
        return None
    return A.query(dt, fields=["name", *fields], filters=filters, limit=None, **kwargs)


def shifts(filters, start, end):
    result = query(
        SHIFT,
        ["company", "department", "therapist", "starts_at", "ends_at", "therapy_type"],
        dict(
            **filters,
            enabled=1,
            verified_by=["is", "set"],
            credential_reference=["is", "set"],
            starts_at=["<", end],
            ends_at=[">", start],
        ),
        order_by="starts_at",
    )
    return None if result is None else roster_absence.effective_shifts(result, start, end)


def diagnostics(row, prices, counts=None):
    config = []
    fees = []
    if "rehab_category_ref" in row and not row.get("rehab_category_ref"):
        config.append("未分类")
    if row.get("category_disabled"):
        config.append("分类已停用")
    if row.get("assessment_setup_required"):
        config.append("缺评估模板")
    if not row.get("default_duration") and "default_duration" in row:
        config.append("缺单次时长")
    relations = row.get("rehab_order_items")
    if (
        relations == []
        and not row.get("hidden_links")
        and row.get("rehab_project_kind") == "Treatment"
    ):
        config.append("未关联医嘱")
    limited = bool(row.get("hidden_links")) or relations is None
    n = 0
    for link in relations or []:
        entry = prices.get(link.get("order_item"))
        if not entry:
            limited = True
            continue
        if not entry["usable"]:
            config.append("医嘱已停用或不适用")
        limited |= entry["restricted"] or entry["scheme"]
        if not entry["lines"] and not entry["restricted"] and not entry["scheme"]:
            fees.append("无启用收费项")
        for line in entry["lines"]:
            n += 1
            limited |= not line["price_access"]
            if line["issue"] and line["requirement"] == "Required":
                fees.append(line["issue"])
    num = counts[row["name"]] if counts is not None else None
    row.update(
        config=list(dict.fromkeys(config)),
        fees=list(dict.fromkeys(fees)),
        limited=limited,
        charge_count=n,
        shift_count=num,
    )


def catalogue_rows(filters):
    """Batch only the fields needed for filters and badges. Limit doc checks to the visible page."""
    A.require(T.TYPE, "read")
    rights = T.permissions()
    fields = A.fields(
        T.TYPE,
        [
            "rehab_treatment_code",
            "rehab_display_label",
            "rehab_short_name",
            "rehab_search_code",
            "rehab_category_ref",
            "rehab_project_kind",
            "rehab_assessment_template",
            "rehab_requires_therapist",
            "rehab_requires_equipment",
            "rehab_booking_required",
            "rehab_default_order_item",
            "default_duration",
            "disabled",
            "rehab_catalog_disabled",
            *T.P.CARE.values(),
        ],
    )
    criteria = T.directory_filters(rights, fields, **filters)
    rows = A.query(
        T.TYPE, fields=["name", *fields], order_by="modified desc,name", limit=None, **criteria
    )
    if not rows:
        return []
    cats = T.P.CATEGORY
    categories = {r.name: r for r in (query(cats, ["category_name", "disabled"], {}) or [])}
    projects = {row.name: row for row in rows}
    for row in rows:
        if rights["can_read_state"]:
            row.enabled = T.project_availability.enabled(row)
        if row.get("rehab_project_kind") == "Assessment" and "rehab_assessment_template" in row:
            row.assessment_setup_required = not row.rehab_assessment_template
        cat = categories.get(row.get("rehab_category_ref"))
        if cat:
            row.update(category_label=cat.category_name, category_disabled=bool(cat.disabled))
    for field in ("rehab_order_items", "rehab_departments"):
        dt, key, link = T.TABLES[field]
        if (
            field not in rights["read_fields"]
            or key not in rights["child_read_fields"][field]
            or not A.can(link, "read")
        ):
            continue
        columns = rights["child_read_fields"][field]
        if field == "rehab_departments" and "company" not in columns:
            continue
        relations = frappe.get_all(
            dt,
            fields=["parent", *columns],
            filters={"parenttype": T.TYPE, "parentfield": field, "parent": ["in", list(projects)]},
            order_by="idx",
        )
        names = list({r[key] for r in relations})
        visible = (
            {
                r.name
                for r in A.query(link, fields=["name"], filters={"name": ["in", names]}, limit=None)
            }
            if names
            else set()
        )
        companies = (
            {r.name for r in A.query("Company", fields=["name"], limit=None)}
            if field == "rehab_departments" and A.can("Company", "read")
            else set()
        )
        for row in rows:
            row[field] = []
        for r in relations:
            row = projects[r.parent]
            if r[key] in visible and (not r.get("company") or r.company in companies):
                row[field].append({k: r[k] for k in columns})
            else:
                row.hidden_links = True
    for row in rows:
        T.redact_default(row)
    return rows


def directory(filters, price_list="", on_date="", focus="all", branch=""):
    filters = A.payload(
        filters,
        (
            "keyword",
            "category",
            "care_setting",
            "order_item",
            "department",
            "project_kind",
            "disabled",
        ),
    )
    results = catalogue_rows(filters)
    on = P.day(on_date, today())
    prices = quote(
        [
            link["order_item"]
            for r in results
            for link in r.get("rehab_order_items", [])
            if link.get("order_item")
        ],
        price_list,
        on,
    )
    work = (
        shifts(
            {"therapy_type": ["in", [r.name for r in results]]},
            now_datetime(),
            get_datetime(today()) + timedelta(days=7),
        )
        if results
        else []
    )
    counts = Counter(r.therapy_type for r in work) if work is not None else None
    flags = Counter()
    categories = Counter()
    labels = {}
    rows = []
    for r in results:
        diagnostics(r, prices, counts)
        kind = r.get("rehab_project_kind") or "Other"
        cat = r.get("rehab_category_ref") or ""
        key = kind + "|" + cat
        labels[key] = r.get("category_label") or (cat if cat else "未分类")
        categories[key] += 1
        if branch and branch not in (key, kind):
            continue
        states = dict(
            all=True,
            enabled=r.get("enabled"),
            config=r["config"],
            fees=r["fees"],
            empty=r["shift_count"] == 0 and r.get("enabled") and r.get("rehab_requires_therapist"),
        )
        flags.update(k for k, v in states.items() if v)
        if states.get(focus):
            rows.append(r)
    return rows, dict(
        metrics=flags,
        branches=[dict(key=k, label=labels[k], count=v) for k, v in categories.items()],
        can_see_shifts=counts is not None,
    )


@frappe.whitelist(methods=["GET"])
def listing(current=1, page_size=20, price_list="", on_date="", focus="all", branch="", **filters):
    size = A.integer(page_size)
    start = (A.integer(current, 1, 100000) - 1) * size
    rows, meta = directory(
        {k: v for k, v in filters.items() if k not in ("cmd", "_")},
        price_list,
        on_date,
        focus,
        branch,
    )
    page = rows[start : start + size]
    for row in page:
        row.can_edit = A.can(T.TYPE, "write", frappe.get_doc(T.TYPE, row.name))
    return A.no_store(dict(data=page, total=len(rows), success=True, **meta))


def impact(name):
    def count(dt, filters):
        if not W.readable(dt, filters):
            return None
        return int(
            A.query(
                dt,
                fields=[{"COUNT": "name", "as": "total"}],
                filters=filters,
                limit=1,
                order_by=None,
            )[0].total
        )

    base = dict(therapy_type=name)
    plans = query(PLAN, ["slots_json"], {"enabled": 1, "ends_on": [">=", today()]})
    return dict(
        orders=count("Rehab Order", {**base, "status": ["not in", ["Cancelled", "Rejected"]]}),
        tasks=count(TASK, {**base, "status": ["in", ["Scheduled", "Accepted"]]}),
        future=count(
            TASK,
            {
                **base,
                "status": ["in", ["Scheduled", "Accepted"]],
                "starts_at": [">=", now_datetime()],
            },
        ),
        completed=count(TASK, {**base, "status": "Completed"}),
        plans=None
        if plans is None
        else sum(
            any(name in s.get("projects", []) for s in json.loads(r.slots_json)) for r in plans
        ),
    )


def history(doc):
    records = [dict(creation=doc.creation, owner=doc.owner, action="创建项目")]
    for event in frappe.get_all(
        "Comment",
        filters=dict(
            reference_doctype=T.TYPE,
            reference_name=doc.name,
            comment_type="Edit",
            creation=[">=", doc.creation],
        ),
        fields=["creation", "owner", "content"],
        limit_page_length=100,
        order_by="creation desc",
    ):
        if (event.content or "").startswith("维护治疗项目"):
            records.append(dict(creation=event.creation, owner=event.owner, action=event.content))
    return sorted(records, key=lambda r: str(r["creation"]), reverse=True)


@frappe.whitelist(methods=["GET"])
def overview(name, price_list="", on_date=""):
    doc = A.checked(T.TYPE, name)
    info = T.get_treatment(name)
    row = info["item"]
    charges = quote(
        [r["order_item"] for r in row.get("rehab_order_items", []) if r.get("order_item")],
        price_list,
        P.day(on_date, today()),
    )
    row["hidden_links"] = info["hidden_links"]
    diagnostics(row, charges)
    booking = B.get_settings(name) if booking_access("read") else None
    return A.no_store(
        dict(**info, charges=charges, booking=booking, impact=impact(name), history=history(doc))
    )


def team_people(scope, day):
    fields = ["therapist", "valid_from", "valid_to"]
    if set(A.fields("Rehab Therapy Team Member", fields, parent=TEAM)) != set(fields):
        return None
    teams = query(TEAM, ["team_name", "members"], dict(**scope, enabled=1))
    if teams is None:
        return None
    by_user = defaultdict(list)
    for team in teams:
        for row in A.checked(TEAM, team.name).members:
            if (not row.valid_from or str(row.valid_from) <= day) and (
                not row.valid_to or str(row.valid_to) >= day
            ):
                by_user[row.therapist].append(team.team_name)
    return by_user


def resources_ready(rules, resources):
    if not rules["requires_equipment"]:
        return True
    counts = Counter(r.equipment_category for r in resources if r.resource_type == "Equipment")
    allowed = rules["equipment_types"]
    if rules["equipment_mode"] == "All":
        return all(counts[r["type"]] >= r["quantity"] for r in allowed)
    return (
        sum(counts[x["type"]] for x in allowed) >= rules["equipment_count"]
        if allowed
        else sum(counts.values()) >= rules["equipment_count"]
    )


@frappe.whitelist(methods=["GET"])
def preflight(name, company, department, on_date="", therapist=""):
    from rehab.staff_project_scope import can_use_account, allowed
    from rehab.treatment_execution_role import matches, project_role
    from rehab.admin_qualification import assert_current
    from rehab.scheduling_api import _visible_link

    doc = A.checked(T.TYPE, name)
    company = A.checked("Company", company).name
    department = A.checked("Medical Department", department).name
    scope = dict(company=company, department=department)
    day = P.day(on_date, today())
    start = get_datetime(day)
    end = start + timedelta(days=1)
    cutoff = max(start, now_datetime())
    issues = []
    warnings = []
    info = T.get_treatment(name)
    required = {
        "default_duration",
        "rehab_departments",
        "rehab_equipment_types",
        "rehab_requires_equipment",
        "rehab_requires_therapist",
        *T.R.FIELDS,
    }
    if doc.meta.has_field("rehab_execution_role"):
        required.add("rehab_execution_role")
    if (
        not required.issubset(info["read_fields"])
        or info["hidden_links"]
        or not booking_access("read")
        or not info["can_read_state"]
    ):
        A.fail("执行配置读取范围不完整，无法预检。", frappe.PermissionError)
    for f, keys in (
        ("rehab_departments", ["company", "department", "is_default"]),
        ("rehab_equipment_types", ["equipment_type", "quantity"]),
    ):
        if not set(keys) <= set(info["child_read_fields"][f]):
            A.fail("缺少执行配置读取权限。", frappe.PermissionError)
    if not info["enabled"]:
        issues.append("项目已停用，不能新开医嘱")
    try:
        if T.execution_department(name, company, department) != department:
            issues.append("本机构的默认执行科室与所选科室不同")
    except frappe.ValidationError:
        issues.append("项目未覆盖所选机构和科室，或未指定默认执行科室")
    rules = T.R.requirements(doc)
    resources = query(
        RESOURCE, ["resource_type", "resource_name", "equipment_category"], dict(**scope, enabled=1)
    )
    if resources is None:
        warnings.append("无权核对场地与设备")
    else:
        if not any(x.resource_type == "Room" for x in resources):
            issues.append("本科室未见启用场地")
        if not resources_ready(rules, resources):
            issues.append("本科室启用设备的类型或数量不足")
    if cutoff >= end:
        issues.append("所选日期已过")
    duration = int(doc.default_duration or 0)
    span = timedelta(minutes=duration)
    fixed = B.fixed_starts(
        frappe._dict(therapy_type=name, company=company, clinical_department=department),
        [start.date()],
        duration,
    )
    if fixed is not None and not any(t >= cutoff for t in fixed):
        issues.append("当天没有符合默认时长的剩余固定时段")
    teams = team_people(scope, day)
    if teams is None:
        warnings.append("无权查看治疗组成员")
    weekly = shifts(scope, start, start + timedelta(days=7))
    if weekly is None:
        warnings.append("未获得人员已核验班次的读取权限")
    day_rows = [r for r in weekly or [] if r.starts_at < end]
    project = [r for r in weekly or [] if r.therapy_type == name]
    people = set(teams or {}) | {r.therapist for r in weekly or []}
    profiles = query("Rehab Staff Project Scope", ["therapist"], dict(company=company))
    people.update(p.therapist for p in profiles or [])
    users = []
    # name is a standard field, not a custom permlevel field.
    if people and W.readable("User", ["full_name"]):
        users = A.query(
            "User",
            fields=["name", "full_name"],
            filters={"name": ["in", sorted(people)]},
            limit=None,
        )
    elif people:
        warnings.append("无权查看人员名称")
    visible = {u.name: u.full_name or u.name for u in users or []}
    if therapist and therapist not in visible:
        A.fail("请选择授权范围内的人员。", frappe.PermissionError)
    staff = []
    role = project_role(name)
    eligible = set()
    for user, label in visible.items():
        ok = (
            can_use_account(user, company)
            and matches(user, role)
            and allowed(user, company, name)
            and _visible_link("Medical Department", department, user)
            and _visible_link(T.TYPE, name, user)
        )
        if ok:
            eligible.add(user)
        staff.append(dict(value=user, label=label, teams=(teams or {}).get(user, []), eligible=ok))
    intervals = []
    if rules["requires_therapist"] and weekly is not None:
        relevant = [r for r in day_rows if not therapist or r.therapist == therapist]
        same = [r for r in relevant if r.therapy_type == name]
        fit = False
        for row in day_rows:
            if row.therapy_type != name:
                continue
            left = max(row.starts_at, cutoff)
            right = min(row.ends_at, end)
            candidates = (
                [left] if fixed is None else [t for t in fixed if left <= t and t + span <= right]
            )
            if not candidates or left + span > right:
                continue
            if not therapist or therapist == row.therapist:
                fit = True
            if row.therapist not in eligible:
                continue
            intervals.append((row.therapist, left, right))

        def available(t):
            ready = set()
            for user, a, b in intervals:
                if user in ready or a > t or b < t + span:
                    continue
                try:
                    assert_current(user, company, department, name, t, t + span)
                except frappe.PermissionError, frappe.ValidationError:
                    continue
                ready.add(user)
            return len(ready) >= rules["therapist_count"] and (not therapist or therapist in ready)

        if not relevant:
            issues.append("当天未见有效的已核验班次，请检查排班、资质和请假")
        elif not same:
            issues.append("当天有排班，但班次未覆盖本治疗项目")
        elif not fit:
            issues.append("剩余连续时段不足或不符合固定时段")
        elif not any(not therapist or u == therapist for u, _, _ in intervals):
            issues.append("人员岗位、项目授权或资质未通过，或不在可见范围")
        elif not any(
            available(t)
            for t in (fixed if fixed is not None else sorted({a for _, a, _ in intervals}))
        ):
            issues.append("未找到满足资质有效期与治疗师人数的共同连续时段")
    return A.no_store(
        dict(
            issues=issues,
            warnings=warnings,
            staff=staff,
            resources=resources,
            shifts=None
            if weekly is None
            else [
                dict(
                    label=visible.get(r.therapist, "人员信息受限"), start=r.starts_at, end=r.ends_at
                )
                for r in project
                if not therapist or therapist == r.therapist
            ],
        )
    )
