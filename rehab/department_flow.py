"""Read-only rehabilitation flow, grouped by each stage's own event date."""

from datetime import date
from functools import cache

import frappe
from frappe.utils import get_datetime

from rehab import (
    assessment_api as tasks,
    assessment_history_sources as history,
    doctor_pathway,
    interim_rules,
    charge_access as access,
    clinical_v8_store as clinical,
    department_flow_rules as rules,
    department_quality as quality,
    execution_charging as billing,
    operations_v13_metrics as metrics,
    operations_v13_store as store,
    order_quality,
    patient_episode_api as episodes,
    patient_visit_console as visits,
    scheduling_api as schedule,
)
from rehab.clinical_v8_reports import marker
from rehab.protocol_permissions import fields_allowed


def _sources(dt, fields):
    access.require(dt, "read")
    if not fields_allowed(dt, set(fields)):
        store.deny()


def _visit_access(dt):
    visits.access()
    if not visits.readable(dt):
        store.deny()
    _sources(
        dt,
        ["status", "admitted_datetime"]
        if dt == visits.IP
        else ["status", "encounter_date", "encounter_time"],
    )
    _sources("Patient", ["name"])


def _visits(company, department, start, now, inpatient):
    dt = visits.IP if inpatient else visits.PE
    _visit_access(dt)
    field = "admitted_datetime" if inpatient else "encounter_date"
    filters = dict(company=company, medical_department=department, docstatus=["!=", 2])
    filters[field] = ["between", [start, str(now) if inpatient else str(now.date())]]
    if not inpatient:
        filters.update(inpatient_record=["is", "not set"], emergency_record=["is", "not set"])
    else:
        filters["status"] = ["in", ["Admitted", "Discharge Scheduled", "Discharged"]]
    for r in quality._rows(dt, filters, ["name"]):
        key = ("ip:" if inpatient else "pe:") + r.name
        visit = visits.checked(key)
        if (visit.company, visit.medical_department) != (company, department):
            store.deny()
        if visit.status == "Cancelled" or (not inpatient and not visits.occurred(visit)):
            continue
        yield key, str(visit.get(field))[:10], visit


def _encounters(rows):
    for key, day, visit in rows:
        linked = False
        for name in _names(
            episodes.EPISODE,
            dict(
                patient=visit.patient,
                company=visit.company,
                encounter_key=key,
                status=["in", ["Active", "Closed"]],
            ),
        ):
            _course(name, visit.patient, visit.company, key)
            linked = True
            break
        yield key, day, "linked" if linked else "unlinked"


def _charts(visits_for, company):
    # The physician-note service has its own access model. Never infer drafts.
    from rehab import physician_chart as chart

    chart.station.clinician()
    if not chart.station.identities(company):
        store.deny()
    for inpatient in (False, True):
        if not visits.readable(visits.IP if inpatient else visits.PE):
            continue
        for key, day, visit in visits_for(inpatient):
            current = chart.visit(key, visit.patient)
            if current.company != company or current.medical_department != visit.medical_department:
                store.deny()
            notes = frappe.db.sql(
                """select n.name,n.patient,n.company,n.encounter_key,n.author,n.note_key,n.revision,n.status,n.creation
                from `tabRehab Physician Note` n where n.patient=%s and n.company=%s and n.encounter_key=%s
                and n.status='Completed' and not exists (
                    select 1 from `tabRehab Physician Note` newer
                    where newer.note_key=n.note_key and newer.revision>n.revision)
                order by n.name limit 1""",
                (visit.patient, company, key),
                as_dict=True,
            )
            if notes:
                chart.visible(notes[0], current)
            yield key, day, "completed" if notes else "missing"


def _names(dt, filters):
    names = frappe.get_all(
        dt, filters=filters, pluck="name", order_by="name", limit_page_length=101
    )
    if len(names) > 100:
        raise quality.TooMany()
    return names


def _course(name, patient, company, key):
    doc, person, _ = episodes.read_episode(name)
    if (doc.patient, doc.company, doc.encounter_key) != (patient, company, key):
        store.deny()
    episodes.visit(person, key, company, native=True)
    return doc


def _courses(company, department, start, now, phase):
    # Episode access is granted through the linked native encounter, not a Desk list.
    # Narrow candidates to permitted patients/visits before applying the online limit.
    patients = tasks._query_for("Patient", frappe.session.user)
    conditions = {
        "opened": ("c.opened_at between %s and %s", (start, str(now))),
        "closed": ("c.status='Closed' and c.closed_at between %s and %s", (start, str(now))),
        "active": (
            "c.status='Active' and c.opened_at<=%s and (c.ends_on is null or c.ends_on>=%s)",
            (str(now), start),
        ),
        "ending": ("c.status='Active' and c.ends_on between %s and %s", (start, str(now.date()))),
    }
    where, period = conditions[phase]
    result = []
    for prefix, dt in (("pe:", visits.PE), ("ip:", visits.IP)):
        if not visits.readable(dt):
            continue
        _visit_access(dt)
        visible = tasks._query_for(dt, frappe.session.user)
        rows = frappe.db.sql(
            f"""select c.name, c.patient, c.encounter_key
            from `tabRehab Patient Episode` c
            join `tab{dt}` v on c.encounter_key=concat(%s,v.name)
            and v.company=c.company and v.patient=c.patient
            where c.company=%s and v.medical_department=%s and v.docstatus!=2
            and v.status!='Cancelled' and v.name in ({visible}) and c.patient in ({patients})
            and {where} order by c.name limit 101""",
            (prefix, company, department, *period),
            as_dict=True,
        )
        if len(rows) + len(result) > 100:
            raise quality.TooMany()
        for row in rows:
            visit = visits.checked(row.encounter_key)
            if (visit.company, visit.medical_department, visit.patient) != (
                company,
                department,
                row.patient,
            ):
                store.deny()
            result.append(_course(row.name, row.patient, company, row.encounter_key))
    if not visits.has_readable_visit_source():
        store.deny()
    return result


def _linked(course, section):
    for name in _names(episodes.LINK, dict(episode=course.name, section=section, status="Active")):
        link, _, current = episodes.read_link(name, course)
        if not current or link.status != "Active" or link.section != section:
            raise ValueError("changed link")
        doc, _ = episodes.source(section, link.source_name)
        yield doc


def _assessed(course, stage, now):
    history.access()
    _sources(tasks.TASK, ["status", "stage", "assessed_at"])
    return any(
        row.stage == stage
        and row.status == "Completed"
        and row.docstatus == 1
        and row.assessed_at
        and (stage == "Initial" or interim_rules.in_window(row.assessed_at, course, now))
        and marker(row.name)["status"] == "Current"
        for row in _linked(course, "assessments")
    )


def _plans(course):
    clinical.access()
    found = set()
    for kind in ("Goal", "Plan"):
        filters = dict(
            kind=kind,
            patient=course.patient,
            company=course.company,
            encounter_key=course.encounter_key,
            patient_episode=course.name,
        )
        for name in _names(clinical.RECORD, filters):
            doc = clinical.read(name, kind=kind)
            if not all(doc.get(k) == v for k, v in filters.items()):
                store.deny()
            if (kind == "Goal" and doc.status != "Superseded") or (
                kind == "Plan" and doc.status in ("Effective", "Completed", "Suspended", "Exited")
            ):
                found.add(kind)
                break
    return "noGoal" if "Goal" not in found else "planned" if "Plan" in found else "noPlan"


def _review(courses, start, end, now):
    # Match the physician workbench's signed review dates, including continued plans.
    clinical.access()
    history.access()
    _sources(tasks.TASK, ["status", "stage", "assessed_at"])
    for course in courses:
        plans = []
        for name in _names(
            clinical.RECORD,
            dict(
                company=course.company,
                patient=course.patient,
                encounter_key=course.encounter_key,
                patient_episode=course.name,
                kind="Plan",
                status="Effective",
            ),
        ):
            plan = clinical.read(name, kind="Plan")
            if plan.status != "Effective" or (
                plan.patient,
                plan.company,
                plan.encounter_key,
                plan.patient_episode,
            ) != (course.patient, course.company, course.encounter_key, course.name):
                store.deny()
            plans.append(doctor_pathway._outline(plan))
        if not plans:
            continue
        reports = [
            dict(name=r.name, stage=r.stage, assessed_at=r.assessed_at, status=r.status)
            for r in _linked(course, "assessments")
            if r.stage == "Interim"
            and r.docstatus == 1
            and r.status == "Completed"
            and marker(r.name)["status"] == "Current"
        ]
        closure = {"assessments": [r["name"] for r in reports]}
        agenda = interim_rules.schedule(
            episodes.public(course, episodes.PUBLIC_EPISODE), plans, reports, closure, now
        )
        for node in agenda["nodes"]:
            day = node["day"]
            if start <= day <= end:
                yield (
                    (node["plan"], day),
                    day,
                    ("matched" if node["candidate"] else "today" if day == end else "overdue"),
                )


def _documentation(course, now):
    from rehab import case_note_api

    case_note_api.access()
    archived = any(
        row.kind == "Summary" and row.status == "Archived" for row in _linked(course, "cases")
    )
    return rules.documentation(_assessed(course, "Final", now), archived)


def _orders(company, department, start, end):
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    report = order_quality.get_board(company, department, days=days)
    if report.get("limit_exceeded"):
        raise quality.TooMany()
    if (report["company"], report["department"], report["start"], report["end"]) != (
        company,
        department,
        start,
        end,
    ) or report["analysis"] is None:
        store.deny()
    for row in report["rows"]:
        if start <= row["start"] <= end:
            yield row["name"], row["start"], rules.assignment(row)


def _booking(company, department, start, now):
    schedule._access()
    filters = dict(company=company, department=department, starts_at=["between", [start, str(now)]])
    for row in quality._rows(schedule.TASK, filters, ["name", "ends_at", "status", "starts_at"]):
        task = schedule._read(row.name)
        if (task.company, task.department) != (company, department):
            store.deny()
        if not task.ends_at or get_datetime(task.ends_at) <= get_datetime(task.starts_at):
            raise ValueError("bad interval")
        yield task


def _arrivals(appointments, now):
    from rehab import schedule_workbench_api, therapist_console, treatment_v9_checkin
    from rehab.treatment_progress import ARRIVED

    schedule_workbench_api.access()
    for task in appointments:
        if task.status == "Cancelled":
            continue
        checked, order, _ = treatment_v9_checkin.task_context(task.name)
        if order.care_setting == "Bedside":
            continue
        if (
            checked.company,
            checked.department,
            checked.patient,
            checked.status,
            checked.starts_at,
        ) != (task.company, task.department, task.patient, task.status, task.starts_at):
            raise ValueError("appointment changed")
        state = therapist_console.arrival(checked)["status"]
        if state == "Unknown":
            raise ValueError("unverified check-in")
        if state in ARRIVED:
            status = "arrived"
        elif (
            state == "Not Arrived"
            and task.status in schedule.ACTIVE
            and get_datetime(task.ends_at) >= now
        ):
            status = "waiting"
        else:
            status = "missing"
        yield task.name, str(task.starts_at)[:10], status


def _execution(company, department, start, end):
    _sources(metrics.RUN, metrics.RUN_FIELDS)
    _sources(metrics.TASK, [*metrics.TASK_FIELDS, "therapy_session"])
    _sources(billing.SESSION, billing.SOURCE)
    for run in metrics.actual(company, department, start, end):
        task = schedule._read(run["task"])
        if (task.patient, task.company, task.department) != (run["patient"], company, department):
            store.deny()
        submitted = False
        if task.therapy_session:
            record = access.checked(billing.SESSION, task.therapy_session)
            submitted = billing.task_matches(task, record)
        yield run["name"], run["end"][:10], "submitted" if submitted else "pending"


def _billing(company, department, start, end):
    # Exactly the current operator's native queues. No cashier impersonation or amounts.
    _sources(schedule.TASK, ["company", "department", "status", "therapy_session"])
    billing._require_queue("Pending", None)
    _sources(billing.INVOICE, ["status", "outstanding_amount"])
    session = frappe.qb.DocType(billing.SESSION)
    scoped = access.ReadQuery().get_query(
        table=schedule.TASK,
        fields=["name"],
        ignore_permissions=False,
        filters={"company": company, "department": department, "status": "Completed"},
        db_query_compat=True,
        order_by=None,
    )
    for settlement, state in (
        (None, "pending"),
        ("Draft", "draft"),
        ("Unpaid", "unpaid"),
        ("PartlyPaid", "partial"),
        ("Settled", "settled"),
        ("RefundDue", "adjustment"),
        ("OffsetDue", "adjustment"),
    ):
        view = "Billed" if settlement else "Pending"
        query = billing.queue_query(view, "", start, end, settlement)
        rows = (
            query.where((session.company == company) & session.rehab_treatment_task.isin(scoped))
            .limit(251)
            .run(as_dict=True)
        )
        if len(rows) > 250:
            raise quality.TooMany()
        for row in rows:
            yield row.name, str(row.start_date)[:10], state


def flow(company, department, start, end, now):
    @cache
    def courses(phase):
        return _courses(company, department, start, now, phase)

    @cache
    def visits_for(inpatient):
        return list(_visits(company, department, start, now, inpatient))

    @cache
    def appointments():
        return list(_booking(company, department, start, now))

    def closure():
        for course in courses("closed"):
            yield course.name, str(course.closed_at)[:10], "closed"
        for course in courses("ending"):
            day = str(course.ends_on)[:10]
            yield course.name, day, "overdue" if day < end else "today"

    scope = (company, department, start, end)
    rows = {
        "outpatient": lambda: _encounters(visits_for(False)),
        "inpatient": lambda: _encounters(visits_for(True)),
        "chart": lambda: _charts(visits_for, company),
        "baseline": lambda: (
            (
                c.name,
                str(c.opened_at)[:10],
                "assessed" if _assessed(c, "Initial", now) else "missing",
            )
            for c in courses("opened")
        ),
        "planning": lambda: ((c.name, str(c.opened_at)[:10], _plans(c)) for c in courses("opened")),
        "orders": lambda: _orders(*scope),
        "arrival": lambda: _arrivals(appointments(), now),
        "booking": lambda: (
            (
                task.name,
                str(task.starts_at)[:10],
                rules.appointment(task.status, get_datetime(task.ends_at), now),
            )
            for task in appointments()
        ),
        "execution": lambda: _execution(*scope),
        "billing": lambda: _billing(*scope),
        "review": lambda: _review(courses("active"), start, end, now),
        "closure": closure,
        "outcome": lambda: (
            (c.name, str(c.closed_at)[:10], _documentation(c, now)) for c in courses("closed")
        ),
        "outpatientContact": lambda: rules.contacts(quality._outpatient_nodes(*scope), start, end),
        "inpatientContact": lambda: rules.contacts(quality._inpatient_nodes(*scope), start, end),
    }
    return {
        key: quality._section(lambda: rules.series(key, start, end, read()))
        for key, read in rows.items()
    }
