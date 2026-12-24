"""Weekly department roster. Distinguish rules, real slots and projected availability."""

import json
from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import getdate, get_datetime, now_datetime
from rehab import (
    charge_access as A,
    roster_api as R,
    roster_console as C,
    roster_detail_console as D,
)
from rehab.roster_permissions import roster_department_scope, require_department
from rehab.roster_rules import AVAILABLE, day, expand
from rehab.staff_project_console import project_rows, project_label
from rehab.roster_renewal import controls

TASK = "Rehab Treatment Task"


def scope(company, department):
    C.access()
    D.access()
    require_department(company, department)
    A.checked("Company", company)
    A.checked("Medical Department", department)


def catalog(company, department):
    """An explicit execution department must cover this institution and unit."""
    from rehab.therapy_catalog import DEPT_TABLE

    rows = project_rows(active=True)
    if not rows:
        return {}
    scoped = defaultdict(set)
    for r in frappe.get_all(
        DEPT_TABLE,
        filters={
            "parent": ["in", [p.name for p in rows]],
            "parenttype": "Therapy Type",
            "parentfield": "rehab_departments",
        },
        fields=["parent", "department", "company"],
    ):
        scoped[r.parent].add((r.company or "", r.department))
    return {
        r.name: project_label(r)
        for r in rows
        if not scoped[r.name]
        or ("", department) in scoped[r.name]
        or (company, department) in scoped[r.name]
    }


def workload(company, department, start, end):
    keys = ["assigned_to", "starts_at", "ends_at", "company", "department", "status"]
    if not A.can(TASK, "read") or not set(keys) <= set(A.fields(TASK, keys)):
        return None
    from rehab.roster_permissions import department_scope
    require_department(company, department)
    tasks = defaultdict(list)
    fields = ["assigned_to", "starts_at", "ends_at"]
    filters = dict(company=company, department=department,
                   status=["in", ["Scheduled", "Accepted", "Completed"]],
                   starts_at=["<", end], ends_at=[">", start])
    if department_scope() == (company, department):
        # The department grant is confined to this board. Return shift totals only.
        rows = frappe.get_all(TASK, fields=fields, filters=filters, limit_page_length=20001)
        if len(rows) > 20000:
            return None
    else:
        rows = A.query(TASK, fields=fields, filters=filters, limit=None)
        if len(rows) != frappe.db.count(TASK, filters=filters):
            return None
    for row in rows:
        tasks[row.assigned_to].append((get_datetime(row.starts_at), get_datetime(row.ends_at)))
    return tasks


def usage(row, tasks):
    if tasks is None:
        return dict(booked=None, minutes=None)
    spans = [
        (get_datetime(p["starts_at"]), get_datetime(p["ends_at"])) for p in row["available_periods"]
    ]
    runs = []
    seen = 0
    for a, b in tasks[row["therapist"]]:
        if a < get_datetime(row["ends_at"]) and b > get_datetime(row["starts_at"]):
            seen += 1
            runs.extend((max(a, x), min(b, y)) for x, y in spans if a < y and x < b)
    # Simultaneous group bookings occupy a single time interval.
    used = 0
    last = None
    for a, b in sorted(runs):
        used += max(0, (b - max(a, last or a)).total_seconds())
        last = max(last or b, b)
    return dict(booked=seen, minutes=int(used // 60))


@frappe.whitelist(methods=["GET"])
@roster_department_scope
def options():
    C.access()
    D.access()
    plans = A.query(
        R.PLAN,
        fields=["company", "department", "plan_title", "name", "enabled"],
        order_by="enabled desc,modified desc",
        limit=1,
    )
    return A.no_store(
        dict(
            **C.get_options(),
            default_scope=dict(company=plans[0].company, department=plans[0].department)
            if plans
            else None,
            site_now=str(now_datetime()),
            timezone=frappe.get_system_settings("time_zone"),
        )
    )


@frappe.whitelist(methods=["GET"])
@roster_department_scope
def week(company, department, start):
    scope(company, department)
    try:
        first = day(start)
    except ValueError as exc:
        A.fail(str(exc))
    last = first + timedelta(days=6)
    now = now_datetime()
    projects = catalog(company, department)
    source = dict(company=company, department=department)
    plans = []
    expected = []
    alerts = []
    persons = set()

    def issue(kind, text, target, plan=None, slot=None, person=None, date=None):
        alerts.append(
            dict(
                kind=kind,
                text=text,
                target=target,
                plan=plan,
                slot=slot,
                therapist=person,
                date=str(date) if date else None,
            )
        )

    def days(doc):
        return expand(
            json.loads(doc.slots_json),
            max(first, getdate(doc.starts_on)),
            min(last, getdate(doc.ends_on)),
        )

    for p in A.query(
        R.PLAN,
        fields=["name"],
        filters=dict(**source, enabled=1, starts_on=["<=", last], ends_on=[">=", first]),
        order_by="modified desc",
        limit=None,
    ):
        doc = A.checked(R.PLAN, p.name)
        view = C.present(doc, detail=True)
        state = controls(doc)
        people = view["staff_choices"]
        plans.append(
            dict(
                name=p.name,
                label=doc.plan_title,
                modified=str(doc.modified),
                revision=doc.revision,
                starts_on=str(doc.starts_on),
                ends_on=str(doc.ends_on),
                staff=people,
                can_generate=view["can_generate"],
                can_write=view["can_write"],
                **state,
            )
        )
        if state.get("notice"):
            issue("续排", state["notice"], "roll", p.name)
        if 0 <= (getdate(doc.ends_on) - now.date()).days <= 7:
            issue("即将到期", f"计划有效期截至 {doc.ends_on}，请核对下一周期。", "plan", p.name)
        if view.get("hidden_links"):
            issue("权限", "人员或项目不完全可见，请管理员核对授权。", "plan", p.name)
            continue
        rules = list(days(doc))
        by_day = defaultdict(set)
        for date, _, _, rule in rules:
            if rule["kind"] in AVAILABLE:
                by_day[date].update(rule["projects"])
        if len({frozenset(v) for v in by_day.values()}) > 1:
            summary = "、".join(
                f"周{'一二三四五六日'[d.weekday()]} {len(items)} 项"
                for d, items in sorted(by_day.items())
            )
            issue(
                "项目差异",
                f"各工作日适用项目不同（{summary}），请核对是否符合计划。",
                "plan",
                p.name,
            )
        for u in people:
            user = u["value"]
            persons.add(user)
            for date, a, b, s in rules:
                expected.append(
                    dict(
                        plan=p.name,
                        therapist=user,
                        date=str(date),
                        start=s["start"],
                        end=s["end"],
                        kind=s["kind"],
                        projects=s["projects"],
                        passed=a <= now,
                    )
                )
    records = A.query(
        R.SLOT,
        fields=["name"],
        filters=dict(**source, work_date=["between", [first, last]]),
        limit=None,
        order_by="work_date,starts_at,name",
    )
    docs = [frappe.get_doc(R.SLOT, r.name) for r in records]
    rows = D.presentation(docs)
    tasks = workload(company, department, first, last + timedelta(days=1))
    projections = defaultdict(list)
    if docs:
        for r in frappe.get_all(
            R.SHIFT,
            fields=["roster_slot", "therapist", "therapy_type", "starts_at", "ends_at"],
            filters=dict(
                **source,
                roster_slot=["in", [d.name for d in docs]],
                enabled=1,
                credential_reference=["is", "set"],
                verified_by=["is", "set"],
            ),
        ):
            projections[r.roster_slot].append(r)
    covered = defaultdict(set)
    generated = defaultdict(list)
    for doc, row in zip(docs, rows):
        user = doc.therapist
        date = row["work_date"]
        persons.add(user)
        generated[(doc.plan, doc.generated_for or user, date)].append(row)
        row.pop("credential_reference", None)
        row.update(usage(row, tasks))
        row["changed"] = json.loads(doc.audit_json or "{}").get("action") not in (
            "Generate",
            "Renew",
        )
        if not row["enabled"]:
            continue
        if row["hr_impacts"]:
            issue(
                "请假冲突",
                "班次与请假、调休或出差重叠，已扣除不可用时间。",
                "detail",
                doc.plan,
                doc.name,
                user,
                date,
            )
        if doc.work_kind not in AVAILABLE:
            continue
        valid = set()
        listed = {p["value"] for p in row["projects"]}
        for r in projections[doc.name]:
            if r.therapist != user or r.therapy_type not in listed:
                continue
            a, b = get_datetime(r.starts_at), get_datetime(r.ends_at)
            if any(
                a < get_datetime(s["ends_at"]) and b > get_datetime(s["starts_at"])
                for s in row["available_periods"]
            ):
                valid.add(r.therapy_type)
                covered[r.therapy_type].add(date)
        if row["available_minutes"] and valid != listed:
            issue(
                "班次异常",
                "可安排项目和已核验班次不一致。",
                "detail",
                doc.plan,
                doc.name,
                user,
                date,
            )
        if (
            row["minutes"] is not None
            and row["available_minutes"]
            and row["minutes"] >= row["available_minutes"]
        ):
            issue(
                "已满", "可见预约已占满该班次的有效时间。", "detail", doc.plan, doc.name, user, date
            )
    gaps = defaultdict(list)
    for rule in expected:
        key = (rule["plan"], rule["therapist"], rule["date"])
        matches = generated[key]
        exact = [
            r
            for r in matches
            if r["starts_at"][11:16] == rule["start"]
            and r["ends_at"][11:16] == rule["end"]
            and r["work_kind"] == rule["kind"]
        ]
        if not matches:
            rule["state"] = "missing"
            gaps[key[:2]].append(rule)
        elif any(
            r["enabled"]
            and r["therapist"] == key[1]
            and sorted(p["value"] for p in r["projects"]) == sorted(rule["projects"])
            for r in exact
        ):
            rule["state"] = "matched"
        else:
            rule["state"] = "changed"
            r = (exact or matches)[0]
            issue(
                "计划差异",
                "实际排班与计划不一致，可能已调班或停班，请核对后处理。",
                "detail",
                key[0],
                r["name"],
                key[1],
                key[2],
            )
    for (plan, user), missing in gaps.items():
        future = [r for r in missing if not r["passed"]]
        if future:
            issue(
                "未生成",
                f"本周还有 {len(future)} 个计划时段尚未生成。",
                "generate",
                plan,
                None,
                user,
                future[0]["date"],
            )
        if any(r["date"] == str(now.date()) and r["passed"] for r in missing):
            issue(
                "今日漏排",
                "今日计划开始时间已过，仅可补排尚未开始的时段。",
                "add",
                plan,
                None,
                user,
                now.date(),
            )
    coverage = [
        dict(value=p, label=label, days=sorted(covered[p])) for p, label in projects.items()
    ]
    if any(not r["days"] for r in coverage):
        issue(
            "项目覆盖",
            f"所选周期有 {sum(not r['days'] for r in coverage)} 个启用项目未见已核验班次。",
            "coverage",
        )
    local = C.department_staff(company, department)
    local_labels = C.readable_users(local)
    for u in sorted(local_labels):
        if u not in persons and C.account_available(u, company, department):
            persons.add(u)
            issue("未排班", "本科室人员未列入本周有效排班，请核对计划适用人员。", "plan", person=u)
    if persons and frappe.db.exists("DocType", "Rehab Admin Record"):
        fields = ["company", "kind", "assigned_to", "status", "valid_to", "data_json"]
        dt = "Rehab Admin Record"
        if A.can(dt, "read") and set(fields) <= set(A.fields(dt, fields)):
            regs = A.query(
                dt,
                fields=["assigned_to", "valid_to", "data_json"],
                filters={
                    "company": company,
                    "assigned_to": ["in", list(persons)],
                    "kind": "qualification",
                    "status": "Active",
                    "valid_to": ["between", [now.date(), now.date() + timedelta(days=15)]],
                },
                limit=None,
            )
            for rec in regs:
                info = json.loads(rec.data_json or "{}")
                project = info.get("therapy_type")
                if info.get("department") == department and project in projects:
                    issue(
                        "资质到期",
                        f"{projects[project]} 的资质记录将在 {str(rec.valid_to)[:10]} 到期，请核对续期。",
                        "qualifications",
                        person=rec.assigned_to,
                    )
    names = C.readable_users(persons)
    return A.no_store(
        dict(
            site_now=str(now),
            start=str(first),
            end=str(last),
            plans=plans,
            staff=[dict(value=u, label=names.get(u, u)) for u in sorted(persons)],
            rules=expected,
            rows=rows,
            issues=alerts,
            coverage=coverage,
            can_load=tasks is not None,
        )
    )
