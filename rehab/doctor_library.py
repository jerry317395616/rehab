"""Read-through helpers for the prescribing drawer. No clinical document writes."""

import json
from uuid import uuid4

import frappe

from rehab import charge_access as A
from rehab import doctor_workstation as station
from rehab.assessment_rules import digest
from rehab.function_access import business_whitelist
from rehab.scheduling_writes import controlled_write
from rehab.therapy_properties import CATEGORY

ORDER = "Rehab Order"


def _visit(key):
    station.clinician()
    return station.source(key, active=True)


def _catalog(visit, care):
    rows = station.treatment_project_choices(
        "", station.project_care_field(visit, care), "", directory=True
    )
    names = {r.get("rehab_category_ref") for r in rows if r.get("rehab_category_ref")}
    categories = {}
    if (
        names
        and A.can(CATEGORY, "read")
        and "category_name" in A.fields(CATEGORY, ["category_name"])
    ):
        categories = {
            c.name: c.category_name
            for c in A.query(
                CATEGORY,
                fields=["name", "category_name"],
                filters={"name": ["in", sorted(names)]},
                limit=None,
            )
        }
    category_visible = "rehab_category" in A.fields("Therapy Type", ["rehab_category"])
    for item in rows:
        ref = item.pop("rehab_category_ref", None)
        label = item.pop("rehab_category", None)
        item["category"] = (
            categories.get(ref)
            or label
            or ("未分类" if category_visible and not ref else "其他项目")
        )
        item["search_code"] = item.pop("rehab_search_code", None)
    return {item["value"]: item for item in rows}


def _preference_key(company, assessment=False):
    prefix = "rehab_scale_picker_v1_" if assessment else "rehab_order_picker_v1_"
    return prefix + digest(company)[:24]


def _preferences(company, lock=False, assessment=False):
    user = frappe.session.user
    if lock:
        frappe.db.sql("select name from tabUser where name=%s for update", user)
    result = frappe.db.sql(
        "select defvalue from tabDefaultValue where parent=%s and defkey=%s"
        + (" for update" if lock else ""),
        (user, _preference_key(company, assessment)),
    )
    if not result:
        return {"favorites": [], "bundles": []}
    try:
        data = json.loads(result[0][0])
        if len(result) != 1 or not isinstance(data, dict) or set(data) != {"favorites", "bundles"}:
            raise ValueError
        if not isinstance(data["favorites"], list) or not all(
            isinstance(v, str) for v in data["favorites"]
        ):
            raise ValueError
        if not isinstance(data["bundles"], list) or not all(
            isinstance(row, dict)
            and set(row) == {"id", "title", "projects"}
            and all(isinstance(row[k], str) for k in ("id", "title"))
            and isinstance(row["projects"], list)
            and all(isinstance(v, str) for v in row["projects"])
            for row in data["bundles"]
        ):
            raise ValueError
        return data
    except ValueError, TypeError:
        A.fail("个人开单设置异常，请联系管理员核对。")


def _personal(data, catalog):
    bundles = []
    for row in data["bundles"]:
        visible = [v for v in row["projects"] if v in catalog]
        bundles.append(
            dict(
                id=row["id"],
                title=row["title"],
                projects=visible,
                unavailable=len(visible) != len(row["projects"]),
            )
        )
    return dict(
        favorites=[v for v in data["favorites"] if v in catalog],
        bundles=bundles,
        version=digest(data),
    )


def _recent(company, catalog):
    fields = ["company", "requested_by", "therapy_type", "status"]
    if not A.can(ORDER, "read") or not set(fields).issubset(A.fields(ORDER, fields)):
        return []
    result = []
    for row in A.query(
        ORDER,
        fields=["name", "therapy_type"],
        filters={
            "company": company,
            "requested_by": frappe.session.user,
            "status": ["in", ["Authorized", "Pending Review", "Awaiting Signature"]],
        },
        order_by="creation desc,name desc",
        limit=150,
    ):
        if row.therapy_type in catalog and row.therapy_type not in result:
            result.append(row.therapy_type)
            if len(result) >= 20:
                break
    return result


@business_whitelist(methods=["GET"])
def picker(key, care_setting):
    visit = _visit(key)
    catalog = _catalog(visit, care_setting)
    return A.no_store(
        dict(
            projects=list(catalog.values()),
            recent=_recent(visit.company, catalog),
            **_personal(_preferences(visit.company), catalog),
        )
    )


@business_whitelist(methods=["POST"])
@controlled_write
def preference(data):
    values = A.payload(
        data, {"key", "care_setting", "action", "project", "title", "projects", "id", "version"}
    )
    visit = _visit(values.get("key"))
    catalog = _catalog(visit, values.get("care_setting"))
    return _update(visit, catalog, values)


def _update(visit, catalog, values, assessment=False):
    prefs = _preferences(visit.company, True, assessment)
    if values.get("version") != digest(prefs):
        A.fail("其他窗口已修改常用项目或套餐，请刷新项目列表。")
    action = values.get("action")
    favorites = prefs["favorites"]
    bundles = prefs["bundles"]
    if action in ("favorite", "unfavorite"):
        project = A.text(values.get("project"))
        if project not in catalog:
            A.fail("当前场景下此项目已不可用，请刷新。")
        if action == "favorite" and project not in favorites:
            if len(favorites) >= 100:
                A.fail("最多收藏100个项目。")
            favorites.insert(0, project)
        elif action == "unfavorite" and project in favorites:
            favorites.remove(project)
    elif action == "save":
        title = A.text(values.get("title"), 40)
        projects = values.get("projects")
        if (
            not isinstance(projects, list)
            or not 1 <= len(projects) <= 30
            or not all(isinstance(p, str) and p in catalog for p in projects)
            or len(projects) != len(set(projects))
        ):
            A.fail("请选择1至30个不重复且当前可用的项目。")
        edit = values.get("id")
        if edit and not any(b["id"] == edit for b in bundles):
            A.fail("原套餐已不存在，请刷新。")
        if any(b["title"] == title and b["id"] != edit for b in bundles):
            A.fail("已有同名个人套餐，请修改名称。")
        if not edit and len(bundles) >= 20:
            A.fail("最多保存20个个人套餐。")
        prefs["bundles"] = [
            dict(id=edit or uuid4().hex, title=title, projects=projects),
            *(b for b in bundles if b["id"] != edit),
        ]
    elif action == "remove":
        target = A.text(values.get("id"))
        prefs["bundles"] = [b for b in bundles if b["id"] != target]
    else:
        A.fail("不支持的个人开单设置。")
    raw = json.dumps(prefs, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode()) > 60000:
        A.fail("个人设置容量不足，请清理不再使用的套餐。")
    frappe.defaults.set_user_default(_preference_key(visit.company, assessment), raw, user=frappe.session.user)
    return A.no_store(_personal(prefs, catalog))


def _schedule(raw):
    try:
        rx = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None
    if (
        not isinstance(rx, dict)
        or rx.get("period_kind") not in ("Calendar", "Rolling")
        or rx.get("equipment") not in ("Required", "Optional")
    ):
        return None
    for k in ("period_days", "period_limit", "gap_minutes"):
        if type(rx.get(k)) is not int or rx[k] < (0 if k == "gap_minutes" else 1):
            return None
    days = rx.get("weekdays")
    if (
        not isinstance(days, list)
        or not days
        or not all(type(d) is int and 0 <= d <= 6 for d in days)
        or len(days) != len(set(days))
    ):
        return None
    return {
        k: rx[k]
        for k in (
            "period_kind",
            "period_days",
            "period_limit",
            "gap_minutes",
            "weekdays",
            "equipment",
        )
    }


def _prior(name, key, visit, catalog):
    doc, _, old_key = station.read_record(name, ORDER)
    if (
        old_key == key
        or doc.status != "Authorized"
        or doc.docstatus == 2
        or doc.patient != visit.patient
        or doc.company != visit.company
        or doc.therapy_type not in catalog
    ):
        return None
    if (
        doc.order_term not in ("Temporary", "Long Term")
        or not doc.sessions_planned
        or not doc.rehab_order_item
    ):
        return None
    schedule = _schedule(doc.prescription_json)
    if not schedule:
        return None
    return dict(
        name=doc.name,
        therapy_type=doc.therapy_type,
        order_item=doc.rehab_order_item,
        start_date=str(doc.start_date),
        end_date=str(doc.end_date),
        sessions=doc.sessions_planned,
        order_term=doc.order_term,
        schedule=schedule,
    )


@business_whitelist(methods=["GET"])
def history(key, care_setting):
    visit = _visit(key)
    catalog = _catalog(visit, care_setting)
    A.require(ORDER, "read")
    if not set(station.NATIVE_FIELDS).issubset(A.fields(ORDER, station.NATIVE_FIELDS)):
        A.fail("当前账号缺少历史医嘱字段权限。", frappe.PermissionError)
    field = "patient_encounter" if key.startswith("pe:") else "inpatient_record"
    rows = A.query(
        ORDER,
        fields=["name", field],
        filters={"patient": visit.patient, "company": visit.company, "status": "Authorized"},
        order_by="creation desc,name desc",
        limit=100,
    )
    result = []
    for row in rows:
        if row.get(field) == visit.name:
            continue
        item = station.quiet(lambda: _prior(row.name, key, visit, catalog), validation=True)
        if item:
            result.append(item)
            if len(result) == 30:
                break
    return A.no_store(result)


def _published(name, company, catalog):
    from rehab import protocol_api as api

    doc = api.read(api.PROTOCOL, name)
    if doc.company != company or doc.kind != "Order Set" or not api.active(doc):
        return None
    value = api.checked(api.normalize, doc.content_json)
    if (
        digest(value) != doc.content_digest
        or not value["treatment_dispatch"]
        or value["kind"] != "Order Set"
    ):
        return None
    if any(row["kind"] != "Treatment" for row in value["items"]):
        return None
    projects = [row["therapy_type"] for row in value["items"]]
    if len(set(projects)) != len(projects) or not all(p in catalog for p in projects):
        return None
    api.validate_links(value)
    return dict(id=doc.name, title=doc.title, projects=projects, version=doc.version)


@business_whitelist(methods=["GET"])
def packages(key, care_setting):
    from rehab import protocol_api as api

    visit = _visit(key)
    fields = [
        "title",
        "version",
        "kind",
        "status",
        "company",
        "review_due_on",
        "content_json",
        "content_digest",
    ]
    if (
        not api.can_apply()
        or not A.can(api.PROTOCOL, "read")
        or not set(fields).issubset(A.fields(api.PROTOCOL, fields))
    ):
        return A.no_store(dict(available=False, bundles=[]))
    catalog = _catalog(visit, care_setting)
    rows = A.query(
        api.PROTOCOL,
        fields=["name"],
        filters={
            "company": visit.company,
            "kind": "Order Set",
            "status": "Published",
            "review_due_on": [">=", api.today()],
        },
        order_by="modified desc",
        limit=100,
    )
    result = []
    for row in rows:
        item = station.quiet(lambda: _published(row.name, visit.company, catalog), validation=True)
        if item:
            result.append(item)
    return A.no_store(dict(available=True, bundles=result))
