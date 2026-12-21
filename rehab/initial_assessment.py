"""Initial evaluation, scoped to one clinical encounter and the attending doctor."""

import json

import frappe

from rehab import assessment_api as tasks, charge_access as access
from rehab import doctor_library as library, doctor_workstation as station
from rehab import intake_hub, patient_course_console as course, physician_chart
from rehab.assessment_profile_sources import resolved_snapshot, source, template_allowed
from rehab.assessment_rules import digest, problem_diagnosis, validate_note
from rehab.clinical_v8_reports import marker
from rehab.function_access import business_whitelist
from rehab.protocol_api import actor_lock, request_key
from rehab.scheduling_writes import controlled_write
from rehab.screening_api import atomic

ACTION = "initial_assessment_report"
FIELDS = ("request", "conclusion", "recommendations", "precautions", "problems")


def _catalog():
    dt = "Patient Assessment Template"
    access.require(dt, "read")
    physician_chart.require_fields(dt, ["assessment_name"])
    if not template_allowed():
        access.fail("当前账号无法读取量表题目。", frappe.PermissionError)
    # Only aggregate the child table for parents returned by the permission-aware query.
    rows = access.query(dt, fields=["name", "assessment_name"], limit=None, order_by="name")
    if not rows:
        return {}
    child = frappe.get_meta(dt).get_field("parameters").options
    counts = dict(
        frappe.db.sql(
            f"""select parent,count(*) from `tab{child}` where parenttype=%s and parentfield='parameters'
            and parent in %s group by parent""",
            (dt, tuple(r.name for r in rows)),
        )
    )
    return {
        r.name: dict(value=r.name, label=r.assessment_name or r.name, count=counts[r.name])
        for r in rows
        if counts.get(r.name)
    }


@business_whitelist(methods=["GET"])
def check_scale(key, template):
    # Resolve the full version at selection and again on issue, not once per library row.
    visit = library._visit(key)
    name = access.text(template)
    try:
        resolved_snapshot(source(name))
    except ValueError as error:
        access.fail(str(error))
    rule = station.O.review_for_item(dict(kind="Assessment", template=name), visit.company)
    return access.no_store(rule)


@business_whitelist(methods=["GET"])
def picker(key):
    visit = library._visit(key)
    catalog = _catalog()
    recent = []
    fields = ["company", "assigned_by", "assessment_template", "status"]
    if access.can(tasks.TASK, "read") and set(fields).issubset(access.fields(tasks.TASK, fields)):
        rows = access.query(
            tasks.TASK,
            fields=["name", "assessment_template"],
            filters={
                "company": visit.company,
                "assigned_by": frappe.session.user,
                "status": ["!=", "Cancelled"],
            },
            order_by="creation desc",
            limit=80,
        )
        recent = list(
            dict.fromkeys(r.assessment_template for r in rows if r.assessment_template in catalog)
        )[:15]
    from rehab import assessment_packages, assessment_routing

    return access.no_store(
        dict(
            scales=list(catalog.values()),
            recent=recent,
            user=frappe.session.user,
            departments=assessment_routing.departments(visit.company),
            packages=assessment_packages.available(visit, catalog),
            **library._personal(library._preferences(visit.company, assessment=True), catalog),
        )
    )


@business_whitelist(methods=["POST"])
@controlled_write
def preference(data):
    values = access.payload(
        data, {"key", "action", "project", "title", "projects", "id", "version"}
    )
    visit = library._visit(values.get("key"))
    return library._update(visit, _catalog(), values, assessment=True)


def _visit(key, patient, write):
    station.clinician()
    doc = station.source(access.text(key, 150), active=write, lock=write)
    pe = doc.doctype == "Patient Encounter"
    assigned = doc.practitioner if pe else doc.primary_practitioner
    if (
        doc.patient != access.text(patient)
        or not assigned
        or assigned not in {r.name for r in station.identities(doc.company)}
    ):
        access.fail("仅本次接诊或主管医师可办理综合评定。", frappe.PermissionError)
    if write and (
        (pe and (doc.docstatus or not station.V.clinical_actor(doc)))
        or (
            not pe
            and (doc.status not in ("Admitted", "Discharge Scheduled") or doc.discharge_datetime)
        )
    ):
        access.fail("当前就诊已结束或不可写，无法变更综合评定。")
    return doc


def _sources(doc, lock):
    filters = course._visit_filters(doc)
    physician_chart.require_fields(
        tasks.TASK,
        [
            *filters,
            "stage",
            "status",
            "total_score",
            "conclusion",
            "assessment_template",
            "assessed_at",
        ],
    )
    field = "patient_encounter" if doc.doctype == "Patient Encounter" else "inpatient_record"
    # Enumerate the whole set under lock. Never certify a partial view or disclose an unreadable row.
    names = frappe.db.sql(
        f"""select name from `tabRehab Assessment Task`
            where patient=%s and company=%s and {field}=%s and stage='Initial'
            and status in ('Assigned','In Progress','Completed') order by name limit 101"""
        + (" for update" if lock else ""),
        (doc.patient, doc.company, doc.name),
    )
    if len(names) > 100:
        access.fail("本次初评任务过多，请核对后再办理。")
    rows, versions = [], []
    for (name,) in names:
        task = tasks._read_task(name, lock=lock)
        physician_chart.check_link(task, doc)
        if task.stage != "Initial" or any(task.get(k) != v for k, v in filters.items()):
            access.fail("评估来源已变化，请重新载入。")
        complete = task.status == "Completed"
        if complete and (task.docstatus != 1 or marker(name, lock)["status"] != "Current"):
            access.fail("初评报告已更正或失效，请核对当前报告后再办理。")
        versions.append([name, str(task.modified), task.status, task.template_digest])
        visible = tasks._public_task(task)
        item = dict(
            name=name,
            status=task.status,
            title=visible.get("template_name_snapshot") or visible.get("assessment_template"),
        )
        if complete:
            item.update(
                {
                    k: visible.get(k)
                    for k in (
                        "total_score",
                        "assessed_at",
                        "submitted_by",
                        "conclusion",
                        "recommendations",
                    )
                }
            )
        from rehab import assessment_coordination as team

        current = team.state(task, lock)
        if current["events"] or current["transfer"]:
            versions[-1].append(current["version"])
        item.update(
            team=current,
            due_date=visible.get("due_date"),
            worker=visible.get("assigned_to"),
            purpose=visible.get("remarks"),
            scale_version=visible.get("template_digest"),
            rule_result=visible.get("rule_result"),
        )
        rows.append(item)
    return rows, digest(versions)


def _checks(doc, key, rows, lock):
    from rehab.assessment_routing import waiting

    pending = frappe.db.sql(
        """select content_json from `tabRehab Clinical Workspace`
           where patient=%s and company=%s and encounter_key=%s and kind='AssessmentOrder'
           and status in ('Pending Review','Pending Signature')"""
        + (" for update" if lock else ""),
        (doc.patient, doc.company, key),
        as_dict=True,
    )
    checks = []
    for label, orders in (("待复核", pending), ("待科室分派", waiting(doc.patient, key, lock))):
        count = sum(json.loads(r.content_json)["item"].get("stage") == "Initial" for r in orders)
        if count:
            checks.append(f"{count} 项初评医嘱{label}")
    for r in rows:
        reasons = []
        if r["status"] != "Completed":
            reasons.append("未完成")
        for k, label in (
            ("transfer", "改派待接收"),
            ("issue", "异常待处理"),
            ("invite", "待专业意见"),
        ):
            if r["team"][k]:
                reasons.append(label)
        if reasons:
            checks.append(f"{r['title']} · {'、'.join(reasons)}")
    return checks


def _snapshot(doc, key, lock=False, owner=None):
    rows, stamp = _sources(doc, lock)
    owner = owner or frappe.session.user
    target = digest([doc.patient, doc.company, key, owner])
    found = frappe.db.sql(
        """select name, creation, extra_json, request_id, request_digest from `tabRehab Patient Operation`
           where action=%s and target=%s and patient=%s and encounter_key=%s
           order by creation desc, name desc limit 1"""
        + (" for update" if lock else ""),
        (ACTION, target, doc.patient, key),
        as_dict=True,
    )
    latest = found[0] if found else None
    stored = json.loads(latest.extra_json) if latest else {}
    current = stored.get("stamp") == stamp
    # Draft text can survive completion of pending scales, but never a removed source.
    reusable = (
        not stored.get("confirmed")
        and stored.get("sources")
        and set(stored["sources"]).issubset({r["name"] for r in rows})
    )
    data = dict(
        patient=doc.patient,
        key=key,
        rows=rows,
        version=digest([target, stamp, latest.name if latest else ""]),
        report=stored.get("report") if current or reusable else None,
        confirmed=current and stored.get("confirmed", False),
        stale=bool(latest and not current),
        number=latest.name if latest and current else None,
        checks=_checks(doc, key, rows, lock),
        author=owner,
        saved_at=str(latest.creation) if current else None,
    )
    return data, target, stamp, latest


@business_whitelist(methods=["GET"])
def report(key, patient):
    return access.no_store(_snapshot(_visit(key, patient, False), key)[0])


def _content(raw, rows, confirm):
    body = access.payload(raw, set(FIELDS))

    def note(value, label, required=False, maximum=4000):
        try:
            return validate_note(value, label, required, maximum)
        except ValueError as error:
            access.fail(str(error))

    result = {
        k: note(body.get(k, ""), "综合评定内容", confirm and k == "conclusion") for k in FIELDS[:-1]
    }
    problems = body.get("problems")
    if not isinstance(problems, list) or len(problems) > 30:
        access.fail("功能问题最多30项。")
    completed = {r["name"] for r in rows if r["status"] == "Completed"}
    choices = {
        "domain": (
            "运动功能",
            "平衡功能",
            "日常生活",
            "认知沟通",
            "言语吞咽",
            "活动与参与",
            "环境因素",
            "其他",
        ),
        "severity": ("轻度", "中度", "重度", "完全受限", "待评定"),
        "priority": ("高", "中", "低"),
    }
    clean = []
    for problem in problems:
        p = access.payload(
            problem, {"source", "title", "observation", "selected", "demand", "followup",
                      "rehab_diagnosis", "diagnosis_code", *choices}
        )
        if (
            not isinstance(p.get("source"), str)
            or p["source"] not in completed
            or not isinstance(p.get("selected"), bool)
        ):
            access.fail("功能问题须关联本次就诊已完成的初评。")
        clean.append(
            dict(
                source=p["source"],
                selected=p["selected"],
                title=note(p.get("title", ""), "功能问题", confirm, 160),
                observation=note(p.get("observation", ""), "基线表现", confirm),
            )
        )
        try:
            clean[-1].update(problem_diagnosis(p, confirm))
        except ValueError as error:
            access.fail(str(error))
        for k, allowed in choices.items():
            if k in p:
                if p[k] not in allowed:
                    access.fail("请核对功能分类、程度和优先级。")
                clean[-1][k] = p[k]
        for k in ("demand", "followup"):
            if k in p:
                clean[-1][k] = note(p[k], "功能问题补充说明", False, 500)
    if confirm and (
        not rows or len(completed) != len(rows) or not any(r["selected"] for r in clean)
    ):
        access.fail("请完成本次全部初评并勾选需要制定目标的功能问题。")
    result["problems"] = clean
    return result


@business_whitelist(methods=["POST"])
@atomic
def save_report(data):
    args = access.payload(data, {"key", "patient", "version", "confirm", "report", "request_id"})
    key = args.get("key")
    actor_lock()
    doc = _visit(key, args.get("patient"), True)
    state, target, stamp, latest = _snapshot(doc, key, True)
    rid = request_key(ACTION, args.get("request_id"))
    fingerprint = digest(args)
    if (
        latest
        and latest.request_id == rid
        and latest.request_digest == fingerprint
        and not state["stale"]
    ):
        return access.no_store(state)
    if state["version"] != args.get("version") or state["confirmed"]:
        access.fail("评定已确认或评估来源已变化，请重新载入核对。")
    confirm = args.get("confirm")
    if not isinstance(confirm, bool) or not state["rows"]:
        access.fail("请核对本次初评任务与保存方式。")
    if confirm and state["checks"]:
        access.fail("综合评定暂不能确认，请处理以下事项。" + "；".join(state["checks"]))
    content = _content(args.get("report"), state["rows"], confirm)
    created = intake_hub.append(
        ACTION,
        target,
        rid,
        dict(
            report=content,
            stamp=stamp,
            confirmed=confirm,
            sources=[r["name"] for r in state["rows"]],
        ),
        person=doc.patient,
        encounter=key,
        stamp=fingerprint,
    )
    state.update(
        report=content,
        confirmed=confirm,
        number=created.name,
        saved_at=str(created.creation),
        version=digest([target, stamp, created.name]),
        stale=False,
    )
    return access.no_store(state)


@business_whitelist(methods=["POST"])
@atomic
def prepare_print(data):
    from rehab import assessment_report_api as printing

    args = access.payload(data, {"key", "patient", "version", "request_id"})
    actor_lock()
    doc = _visit(args.get("key"), args.get("patient"), False)
    state, target, _, _ = _snapshot(doc, args["key"], True)
    if not state["confirmed"] or state["checks"] or state["version"] != args.get("version"):
        access.fail("仅可打印已确认且来源未变化的综合评定，请重新核对。")
    for row in state["rows"]:
        if not printing.options(row["name"])["can_print"]:
            access.fail("缺少患者、就诊或评估报告打印权限，请联系管理员。", frappe.PermissionError)
    person = printing.person(doc.patient)
    action = "initial_report_print"
    intake_hub.append(
        action,
        target,
        request_key(action, args.get("request_id")),
        dict(number=state["number"], version=state["version"]),
        person=doc.patient,
        encounter=args["key"],
    )
    return access.no_store(dict(**state, patient_name=person.patient_name, company=doc.company))


@business_whitelist(methods=["GET"])
def mine(key):
    visit = library._visit(key)
    filters = dict(
        course._visit_filters(visit),
        assigned_role="Rehab Physician",
        assigned_to=frappe.session.user,
        status=["in", ["Assigned", "In Progress"]],
        docstatus=0,
    )
    result = []
    for name in frappe.get_list(
        tasks.TASK, filters=filters, pluck="name", order_by="due_date asc", limit_page_length=0
    ):
        doc = tasks._read_task(name)
        if tasks._capabilities(doc)["can_edit"]:
            row = tasks._public_task(doc)
            result.append(
                {
                    k: row.get(k)
                    for k in ("name", "assessment_template", "stage", "status", "due_date")
                }
            )
    return access.no_store(result)


def goal_source(patient, key, ref, task):
    ref = access.payload(ref, {"number", "index"})
    state = _snapshot(_visit(key, patient, True), key, True)[0]
    i = ref.get("index")
    if (
        not state["confirmed"]
        or state["checks"]
        or state["number"] != ref.get("number")
        or type(i) is not int
        or not 0 <= i < len(state["report"]["problems"])
    ):
        access.fail("综合评定或功能问题已变更，请重新选取。")
    problem = state["report"]["problems"][i]
    if not problem["selected"] or task != problem["source"]:
        access.fail("功能问题与基线评估不匹配，请重新核对。")
    row = next(r for r in state["rows"] if r["name"] == task)
    return dict(
        number=state["number"],
        index=i,
        title=problem["title"],
        **{k: problem[k] for k in ("rehab_diagnosis", "diagnosis_code", "domain", "severity", "priority")
           if k in problem},
        scale=row["title"],
        score=row["total_score"],
        date=str(row.get("assessed_at") or ""),
        version=row.get("scale_version"),
    )


def chart_source(doc, name=None, lock=False):
    key = ("pe:" if doc.doctype == "Patient Encounter" else "ip:") + doc.name
    state = _snapshot(_visit(key, doc.patient, False), key, lock)[0]
    if not state["confirmed"] or state["checks"] or (name is not None and name != state["number"]):
        if name is not None:
            physician_chart.deny()
        return None
    content = state["report"]
    lines = [f"{r['title']} {r['total_score']} 分" for r in state["rows"]]
    for problem in content["problems"]:
        label = problem["title"] + "（" + problem["observation"] + "）"
        if problem.get("rehab_diagnosis"):
            code = f"（院内编码 {problem['diagnosis_code']}）" if problem.get("diagnosis_code") else ""
            label = f"康复诊断 {problem['rehab_diagnosis']}{code}，功能问题 {label}"
        lines.append(label)
    for k, label in (
        ("conclusion", "综合结论"),
        ("precautions", "风险与注意事项"),
        ("recommendations", "康复建议"),
    ):
        if content.get(k):
            lines.append(label + "：" + content[k])
    item = dict(
        name=state["number"],
        kind="initial_report",
        title="初期康复综合评定",
        body=" · ".join(lines),
    )
    return dict(**item, stamp=digest([state["version"], item]))
