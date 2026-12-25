"""Encounter-bound clinical pathway. Native services own every clinical write."""

import json

import frappe
from frappe.utils import getdate, get_datetime, now_datetime

from rehab import assessment_api, charge_access as access, dispatch_console
from rehab import (
    clinical_v8_api as clinical,
    clinical_v8_plans as plans,
    clinical_v8_store as store,
)
from rehab import doctor_workstation as station, interim_rules
from rehab import patient_course_console as course
from rehab import patient_episode_api as episodes, physician_chart
from rehab.clinical_v8_reports import marker
from rehab.function_access import business_whitelist
from rehab.protocol_api import actor_lock, version
from rehab.screening_api import atomic


def visible(fn):
    return station.quiet(fn, validation=True)


def _task(name, doc):
    row = assessment_api._read_task(name)
    physician_chart.check_link(row, doc)
    if row.status not in ("Assigned", "In Progress", "Completed") or (
        row.status == "Completed" and (row.docstatus != 1 or marker(name)["status"] != "Current")
    ):
        return None
    data = assessment_api._public_task(row)
    if not data.get("stage") or not data.get("status"):
        return None
    result = {
        k: data.get(k)
        for k in (
            "name",
            "stage",
            "status",
            "assessment_template",
            "template_name_snapshot",
            "due_date",
            "assessed_at",
            "total_score",
            "conclusion",
        )
    }
    # Frappe numeric fields default to zero even on unassessed tasks.
    if row.status != "Completed":
        result.update(total_score=None, conclusion=None)
    return result


def _reports(doc):
    filters = course._visit_filters(doc)
    physician_chart.require_fields(assessment_api.TASK, [*filters, "stage", "status"])
    rows = access.query(
        assessment_api.TASK,
        fields=["name"],
        filters={**filters, "status": ["in", ["Assigned", "In Progress", "Completed"]]},
        order_by="creation desc,name desc",
        limit=201,
    )
    if len(rows) > 200:
        access.fail("本次就诊评估过多，请在评估医嘱中核对。")
    result = []
    for row in rows:
        task = visible(lambda: _task(row.name, doc))
        if task:
            result.append(task)
    return result


def _chart_state(doc, key):
    station.clinician()
    rows = frappe.get_all(
        physician_chart.NOTE,
        filters={
            "patient": doc.patient,
            "company": doc.company,
            "encounter_key": key,
            "author": frappe.session.user,
        },
        fields=["note_key", "status", "revision"],
        order_by="revision desc",
        limit_page_length=0,
    )
    latest = {}
    for row in rows:
        latest.setdefault(row.note_key, row.status)
    return dict(
        drafts=list(latest.values()).count("Draft"),
        completed=list(latest.values()).count("Completed"),
    )


def _record(doc, key, episode, name, kind, lock=False):
    row = store.read(name, lock=lock, kind=kind)
    if (row.patient, row.company, row.encounter_key, row.patient_episode) != (
        doc.patient,
        doc.company,
        key,
        episode,
    ):
        store.deny()
    return row


def _outline(row):
    value = json.loads(row.content_json)
    own = row.author == frappe.session.user
    if row.kind == "Plan" and row.status in ("Draft", "Returned") and not own:
        return None
    result = dict(
        name=row.name,
        modified=str(row.modified),
        revision=row.revision,
        title=value["title"],
        author=row.author,
        reviewer=row.reviewer,
        status=row.status,
        previous=row.previous_record,
        own=own,
        reviewable=row.status == "Pending Review"
        and row.reviewer == frappe.session.user
        and not own
        and store.clinical()
        and _review_role(frappe.session.user, row.company),
    )
    if row.kind == "Goal":
        result.update(
            goal_type=value.get("goal_type"),
            parent=value.get("parent"),
            target=value.get("target"),
            due_on=value.get("due_on"),
            baseline=value.get("baseline"),
            method=value.get("method"),
            baseline_observation=value.get("baseline_observation"),
        )
        if value.get("initial_problem") and visible(lambda: store.evidence(
                dict(doctype="Rehab Assessment Task",name=value["baseline"]),row.patient,row.encounter_key)):
            result["initial_problem"]=value["initial_problem"]
        from rehab.goal_followup import project
        result.update(project(row,value))
    else:
        result["content"] = {
            k: value.get(k)
            for k in (
                "title",
                "goals",
                "starts_on",
                "ends_on",
                "review_on",
                "clinical_note",
                "preset_origin",
                "reason",
            )
        }
        result["content"]["items"] = [
            {
                k: item.get(k)
                for k in (
                    "therapy_type",
                    "frequency",
                    "sessions",
                    "purpose",
                    "resource",
                    "team",
                    "responsible_role",
                    "starts_on",
                    "ends_on",
                    "review_on",
                    "reuse_order",
                    "goal_ids",
                    "schedule",
                )
            }
            for item in value.get("items", [])
        ]
        from rehab.plan_execution import annotate
        annotate(row,result)
        custom = False
        for ref in value.get("evaluations") or []:
            if isinstance(ref, dict) and ref.get("pathway_assessment"):
                source = ref["pathway_assessment"]
                store.evidence(
                    {"doctype": assessment_api.TASK, "name": source["name"]},
                    row.patient,
                    row.encounter_key,
                    False,
                )
                result["content"]["assessment"] = source["name"]
            else:
                custom = True
        simple = not custom and not any(
            value.get(k)
            for k in (
                "source_template",
                "stages",
                "snapshot",
                "signers",
                "special_arrangement",
                "admission_conditions",
                "summary",
            )
        )
        result["editable"] = simple and own and row.status in ("Draft", "Returned")
        result["can_revise"] = simple and row.status == "Effective"
        if row.status in ("Returned", "Effective"):
            events = frappe.get_all(
                store.EVENT,
                filters={
                    "record": row.name,
                    "action": ["in", ["Review Returned", "Review Approved"]],
                },
                fields=["note"],
                order_by="creation desc",
                limit_page_length=1,
            )
            result["decision_note"] = events[0].note if events else ""
    return result


def _records(doc, key, episode, kind):
    names = frappe.get_all(
        store.RECORD,
        filters={
            "kind": kind,
            "patient": doc.patient,
            "company": doc.company,
            "encounter_key": key,
            "patient_episode": episode,
            "status": ["!=", "Superseded"]
            if kind == "Goal"
            else ["in", ["Draft", "Returned", "Effective", "Superseded", "Pending Review", "Suspended","Completed","Exited"]],
        },
        pluck="name",
        order_by="modified desc",
        limit_page_length=0,
    )
    result = []
    for name in names:
        row = visible(lambda: _outline(_record(doc, key, episode, name, kind)))
        if row:
            result.append(row)
    return result


def _closure(patient, key, episode):
    from rehab import case_note_api as notes

    sources = episodes.selected_sources(episode, patient, key)["sources"]
    state = dict(assessments=sources["assessments"], summaries=[])
    for name in sources["cases"]:
        item = visible(lambda: notes.get_note(name))
        if item and item["kind"] == "Summary":
            state["summaries"].append(
                dict(
                    name=name,
                    status=item["status"],
                    title=item["payload"]["title"],
                    followup=item["payload"]["summary"].get("followup"),
                )
            )
    state["assessments"] = [
        name for name in state["assessments"] if visible(lambda: assessment_api._read_task(name))
    ]
    return state


def _link_hints(reports, rows, focus, now):
    linked = set(frappe.get_all(
        episodes.LINK,
        filters={
            "section": "assessments",
            "source_name": ["in", [r["name"] for r in reports]],
            "status": ["in", ["Active", "Pending"]],
        },
        pluck="source_name",
        limit_page_length=0,
    ))
    for report in reports:
        if interim_rules.link_candidate(report, rows, linked, now) != focus["name"]:
            continue
        result = visible(lambda: episodes.source("assessments", report["name"]))
        if not result:
            continue
        _, identity = result
        if identity.get("context_verified") and all(
            identity.get(k) and identity[k] == focus.get(k) for k in ("patient", "company", "encounter_key")
        ):
            report["link_candidate"] = focus["name"]


@business_whitelist(methods=["GET"])
def workspace(patient, key, episode=None):
    doc = course._visit(patient, key)
    data = visible(lambda: course.workspace(patient, key))
    rows = data["episodes"] if data else []
    focus = (
        next((r for r in rows if r["name"] == episode), None)
        if episode
        else next((r for r in rows if r["status"] == "Active"), rows[0] if rows else None)
    )
    if episode and not focus:
        store.deny()
    name = focus["name"] if focus else None
    now = now_datetime()
    active_plans = _records(doc, key, name, "Plan") if name else []
    reports = visible(lambda: _reports(doc))
    closure = visible(lambda: _closure(patient, key, name)) if name else None
    if reports and closure and data and data["editable"] and focus and focus["status"] == "Active":
        visible(lambda: _link_hints(reports, rows, focus, now))
    return access.no_store(
        dict(
            patient=doc.patient,
            key=key,
            now=str(now),
            chart=visible(lambda: _chart_state(doc, key)),
            episodes=rows if data else None,
            focus=name,
            editable=bool(data and data["editable"] and focus and focus["status"] == "Active"),
            goals=_records(doc, key, name, "Goal") if name else [],
            plans=active_plans,
            reports=reports,
            closure=closure,
            interim=interim_rules.schedule(focus, active_plans, reports, closure, now),
            finals=interim_rules.finals(focus, reports, closure, now),
            teams=data["teams"] if data else [],
            orders=data["orders"] if data else [],
            plan_rights=data.get("plan_missing_permissions") if data else None,
        )
    )


def _review_role(user, company):
    return {"Rehab Physician", "Rehab Clinical Reviewer"} <= store.V.live_roles(
        user
    ) and station.doctor_account(user, company)


def _can_review(user, doc, key, plan):
    if user == frappe.session.user or not _review_role(user, doc.company):
        return False
    store.staff(user, doc.patient, key, doc.company, professional=True)
    content = json.loads(plan.content_json)
    reports = {
        json.loads(store.read(goal, kind="Goal").content_json).get("baseline")
        for goal in content.get("goals", [])
    }
    reports.update(
        ref["pathway_assessment"]["name"]
        for ref in content.get("evaluations") or []
        if isinstance(ref, dict) and ref.get("pathway_assessment")
    )
    for report in reports:
        if not report:
            return False
        task = assessment_api._read_task(report)
        if not assessment_api.task_permission(task, "read", user=user) or not frappe.has_permission(
            assessment_api.TASK, "read", doc=task, user=user
        ):
            return False
    return True


@business_whitelist(methods=["GET"])
def reviewers(patient, key, episode, name, keyword=""):
    doc = course._visit(patient, key, write=True)
    plan = _record(doc, key, episode, name, "Plan")
    if plan.author != frappe.session.user or plan.status not in ("Draft", "Returned"):
        store.deny()
    from rehab import plan_review_inbox as inbox
    result = []
    for item in clinical._directory_rows(doc.company, keyword):
        user = item["value"]
        if "Rehab Clinical Reviewer" not in item["roles"]:
            continue
        if visible(lambda: _can_review(user, doc, key, plan)):
            result.append(dict(value=user, label=item["label"]))
        elif visible(lambda: inbox.candidate(user, doc, plan)):
            result.append(dict(value=inbox.PREFIX + user, label=item["label"] + " · 仅复核本方案"))
        if len(result) == 30:
            break
    return access.no_store(result)


@business_whitelist(methods=["POST"])
@atomic
def link_reassessment(data):
    """Bind an open reassessment explicitly before treatment staff record it."""
    from rehab.patient_outcome_console import course as writable_course

    v = access.payload(data, {"patient", "key", "episode", "name", "request", "confirmed"})
    patient, key = v["patient"], v["key"]
    doc = course._visit(patient, key, write=True)
    process = writable_course(patient, key, v["episode"], write=True)
    task = assessment_api._read_task(v["name"], lock=True)
    physician_chart.check_link(task, doc)
    if (
        doc.doctype != station.V.PE
        or task.stage not in ("Interim", "Final")
        or task.status not in ("Assigned", "In Progress")
        or task.docstatus
    ):
        access.fail("请选择本次门诊待完成的中期或终期评估。")
    if not process.starts_on or not process.ends_on:
        access.fail("请先核对疗程起止日期。")
    _, identity = episodes.source("assessments", task.name)
    if (
        not identity["context_verified"]
        or identity["encounter_key"] != key
        or v.get("confirmed") is not True
    ):
        access.fail("请核对并确认评估任务与所选疗程。")
    result = episodes.add_source(
        process.name, "assessments", task.name, v["request"], confirmed=True
    )
    return access.no_store(dict(name=result["link"]["name"], episode=process.name))


@business_whitelist(methods=["GET"])
def tracking(patient, key, name):
    doc = course._visit(patient, key)
    order, _, original = station.read_record(name, "Rehab Order")
    if original != key or order.patient != patient or order.company != doc.company:
        store.deny()

    def assignments():
        # Rules do not allow generic queries. Use the scoped dispatch endpoint,
        # including its staff and team redactions.
        items = dispatch_console.get_detail(order.name)["history"]
        current = next(
            (r for r in items if get_datetime(r["effective_from"]) <= now_datetime()), None
        )
        return [
            dict(
                name=r["name"],
                action=r["action"],
                team=r["team"],
                therapist=r["person"],
                effective=r["effective_from"],
                active=r is current and r["action"] == "分派责任",
            )
            for r in items
        ]

    def complete_rows(doctype, filters, rows):
        # A filtered task list is not proof that the order has no bookings.
        if len(rows) != frappe.db.count(doctype, filters=filters):
            store.deny()
        return rows

    def tasks():
        dt = "Rehab Treatment Task"
        fields = [
            "patient",
            "company",
            "therapy_type",
            "rehab_order",
            "status",
            "starts_at",
            "ends_at",
            "assigned_to",
        ]
        physician_chart.require_fields(dt, fields)
        rows = access.query(
            dt,
            fields=["name"],
            filters={"rehab_order": name},
            order_by="starts_at desc",
            limit=None,
        )
        result = []
        for row in rows:
            task = visible(lambda: access.checked(dt, row.name))
            if not task or (task.patient, task.company, task.rehab_order, task.therapy_type) != (
                patient,
                doc.company,
                name,
                order.therapy_type,
            ):
                continue
            result.append(
                dict(
                    name=task.name,
                    status=task.status,
                    starts=str(task.starts_at),
                    ends=str(task.ends_at),
                    therapist=task.assigned_to,
                )
            )
        return complete_rows(dt, {"rehab_order": name}, result)

    def sessions():
        physician_chart.require_fields(
            "Therapy Session", ["rehab_order", "patient", "company", "start_date", "start_time"]
        )
        filters = {
            "rehab_order": name,
            "patient": patient,
            "company": doc.company,
            "docstatus": 1,
        }
        rows = access.query(
            "Therapy Session",
            fields=["name", "start_date", "start_time"],
            filters=filters,
            order_by="start_date desc",
            limit=None,
        )
        result = []
        for row in rows:
            item = visible(lambda: physician_chart.summary("session", row.name, doc))
            if item:
                result.append(dict(item, starts=f"{row.start_date} {row.start_time or '00:00:00'}"))
        return complete_rows("Therapy Session", filters, result)

    from rehab.physician_order_progress import summaries, assignment_status
    result = dict(patient=patient, key=key, name=name, assignments=visible(assignments),
                  tasks=visible(tasks), sessions=visible(sessions))
    if any(result[k] is None for k in ('assignments', 'tasks', 'sessions')):
        summary = visible(lambda: summaries(doc, [order]).get(name))
        if summary:
            summary['assignment'] = visible(lambda: assignment_status(order))
            result['summary'] = summary
    return access.no_store(result)


def _plan_data(value, doc, key, episode):
    raw = access.payload(
        value,
        {
            "title",
            "goals",
            "items",
            "starts_on",
            "ends_on",
            "review_on",
            "clinical_note",
            "reason",
            "assessment",
        },
    )
    if raw.get("reason"):
        raw = dict(raw, reason=store.rule(store.text, raw["reason"], "方案调整原因", True, 2000))
    goals = raw.get("goals")
    if (
        not isinstance(goals, list)
        or not goals
        or not all(isinstance(g, str) for g in goals)
        or len(goals) != len(set(goals))
    ):
        access.fail("请关联本疗程内的康复目标。")
    if not all(raw.get(k) for k in ("starts_on", "ends_on", "review_on")):
        access.fail("请明确治疗起止日期和复评日期。")
    if (episode.starts_on and getdate(raw["starts_on"]) < getdate(episode.starts_on)) or (
        episode.ends_on and getdate(raw["ends_on"]) > getdate(episode.ends_on)
    ):
        access.fail("方案日期须在本疗程范围内。")
    items = raw.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 50:
        access.fail("请选择 1 至 50 项治疗项目。")
    available = {
        p["value"]
        for p in station.treatment_project_choices(
            "", station.project_care_field(doc, ""), "", directory=True
        )
    }
    if doc.doctype == station.V.IP:
        available.update(
            p["value"]
            for p in station.treatment_project_choices(
                "", station.project_care_field(doc, "Bedside"), "", directory=True
            )
        )
    for item in items:
        if not isinstance(item, dict) or item.get("therapy_type") not in available:
            access.fail("治疗项目不适用于本次就诊或已停用，请重新选择。")
        team = access.checked("Rehab Therapy Team", item.get("team"))
        if (
            team.company != doc.company
            or team.department != doc.medical_department
            or not team.enabled
        ):
            store.deny()
    data = dict(raw, physician=frappe.session.user, clinical_note=raw.get("clinical_note") or "")
    report = data.pop("assessment", None)
    if report:
        evidence = store.evidence(dict(doctype=assessment_api.TASK, name=report), doc.patient, key)
        data["evaluations"] = [{"pathway_assessment": evidence}]
    return plans.normalize_plan(data, doc.patient, key, episode.name, True)


def _check_prior(doc, key, episode, predecessor, exclude=None):
    old = _record(doc, key, episode, predecessor, "Plan", True)
    if old.status != "Effective":
        access.fail("原方案已失效，请核对当前生效版本。")
    if frappe.db.exists(
        store.RECORD,
        {
            "kind": "Plan",
            "previous_record": old.name,
            "status": ["in", ["Draft", "Returned", "Pending Review", "Effective"]],
            "name": ["!=", exclude or ""],
        },
    ):
        access.fail("已有后续版本，请先处理该版本。")
    return old


@business_whitelist(methods=["GET"])
def impact(patient, key, episode, name):
    doc = course._visit(patient, key, write=True)
    row = _record(doc, key, episode, name, "Plan")
    if (
        row.author != frappe.session.user
        or row.status not in ("Draft", "Returned")
        or not row.previous_record
    ):
        store.deny()
    value = plans.preview(
        "impact", dict(name=row.previous_record, content=json.loads(row.content_json))
    )
    return access.no_store(
        dict(token=value["token"], notice=value["notice"], modified=str(row.modified))
    )


@business_whitelist(methods=["POST"])
@atomic
def change(data):
    v = access.payload(
        data,
        {
            "patient",
            "key",
            "episode",
            "request",
            "action",
            "plan",
            "preset",
            "name",
            "previous",
            "modified",
            "reviewer",
            "note",
            "decision",
            "token",
            "evaluation",
        },
    )
    patient, key, episode, action = v["patient"], v["key"], v["episode"], v["action"]
    if action not in ("plan_save", "plan_submit", "plan_review", "goal_evaluate"):
        store.deny()
    visit = course._visit(patient, key, write=True)
    actor_lock()
    process = course._active_episode(patient, key, episode)
    if process.company != visit.company:
        store.deny()
    request = access.text(v["request"], 80)
    name = v.get("name")
    row = (
        _record(visit, key, episode, name, "Goal" if action == "goal_evaluate" else "Plan", True)
        if name
        else None
    )
    args = dict(patient=patient, encounter=key, episode=episode)
    if row:
        args.update(name=row.name, expected_modified=v.get("modified"))
    elif action != "plan_save":
        store.deny()
    if action == "plan_save":
        args["content"] = _plan_data(v["plan"], visit, key, process)
        if v.get("preset"):
            args["preset"] = access.payload(v["preset"], {"id", "version"})
        if row and row.author != frappe.session.user:
            store.deny()
        if not row and v.get("previous"):
            args["previous"] = access.text(v["previous"])
        if (args.get("previous") or row and row.previous_record) and not (
            args["content"].get("reason") or ""
        ).strip():
            access.fail("请填写方案调整原因。")
    elif action == "goal_evaluate":
        value = access.payload(
            v["evaluation"],
            {"observation", "outcome", "observed_at", "recommendations", "reason", "assessment", "actual"},
        )
        args["evaluation"] = {
            k: value.get(k) or ""
            for k in ("observation", "outcome", "observed_at", "recommendations", "reason")
        }
        if "actual" in value:
            args["evaluation"]["actual"]=value["actual"]
        args["evaluation"]["evidence"] = dict(doctype=assessment_api.TASK, name=value["assessment"])
    elif action == "plan_submit":
        if row.author != frappe.session.user:
            store.deny()
        args.update(
            reviewer=access.text(v["reviewer"]),
            note=store.rule(store.text, v.get("note") or "", "送审说明", False, 2000),
            token=v.get("token"),
        )
        if args["reviewer"] == frappe.session.user:
            access.fail("请指定另一位临床医师复核。")
        from rehab import plan_review_inbox as inbox
        if args["reviewer"].startswith(inbox.PREFIX):
            if not inbox.candidate(args["reviewer"][len(inbox.PREFIX):], visit, row):
                store.deny()
        elif not _can_review(args["reviewer"], visit, key, row):
            store.deny("复核人需要复核授权及本次就诊、相关评估的读取权限。")
    else:
        if not _review_role(frappe.session.user, visit.company):
            store.deny()
        args.update(
            decision=v["decision"],
            note=store.rule(store.text, v.get("note"), "复核意见", True, 2000),
        )
    # Delegate retries to the clinical receipt and its request digest check.
    if not frappe.db.exists(store.OP, {"actor": frappe.session.user, "request_id": request}):
        if row:
            version(row, v.get("modified"))
        if row and action == "plan_save" and not _outline(row)["editable"]:
            store.deny()
        previous = row.previous_record if row and row.kind == "Plan" else args.get("previous")
        if previous and args.get("decision") != "return":
            old = _check_prior(visit, key, episode, previous, name)
            if not row:
                if not _outline(old)["can_revise"]:
                    access.fail("此方案含专项配置，请从原方案入口调整。")
                version(old, v.get("modified"))
        from rehab.interim_review import check_source

        if action == "plan_save":
            for ref in args["content"].get("evaluations") or []:
                check_source(ref["pathway_assessment"]["name"], process, lock=True)
        if action == "goal_evaluate":
            if row.status == "Superseded":
                access.fail("目标已有更新版本，请刷新后评价。")
            report = _task(v["evaluation"]["assessment"], visit)
            if (
                not report
                or report["status"] != "Completed"
                or report["stage"] not in ("Interim", "Final")
            ):
                access.fail("请引用当前就诊已完成的中期或终期评估。")
            check_source(report["name"], process, lock=True)
            if (
                report.get("assessed_at")
                and value.get("observed_at")
                and get_datetime(value["observed_at"]) < get_datetime(report["assessed_at"])
            ):
                access.fail("目标评价时间不能早于所引用的评估。")
        if row and action in ("plan_submit", "plan_review") and args.get("decision") != "return":
            value = json.loads(row.content_json)
            for ref in value.get("evaluations") or []:
                if isinstance(ref, dict) and ref.get("pathway_assessment"):
                    source = store.evidence(ref["pathway_assessment"], patient, key)
                    check_source(source["name"], process, lock=True)
    return access.no_store(clinical.command(action, request, args))
