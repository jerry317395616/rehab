"""Live single-department indicators. Never expose patient, visit, order or user IDs."""

import json
from datetime import date, timedelta

import frappe
from frappe.utils import get_system_timezone, now_datetime

from rehab import (
    assessment_api as tasks,
    assessment_history_sources as history,
    assessment_progress as progress,
    assessment_progress_rules as scoring,
    charge_access as access,
    department_quality_rules as rules,
    followup_api as discharge,
    interim_rules,
    operations_v13_metrics as metrics,
    operations_v13_store as store,
    order_quality,
    patient_episode_api as episodes,
    patient_visit_console as visits,
    workstation_summary as summary,
)
from rehab.function_access import business_whitelist
from rehab.protocol_permissions import fields_allowed
from rehab.role_catalog import LEAD


class TooMany(Exception):
    pass


def _section(read):
    messages = list(frappe.local.message_log or [])
    try:
        return dict(state="ok", data=read())
    except frappe.PermissionError:
        return dict(state="restricted")
    except TooMany:
        return dict(state="limit")
    except frappe.ValidationError, frappe.DoesNotExistError, ValueError, KeyError:
        return dict(state="unverified")
    finally:
        frappe.local.message_log = messages


def _rows(dt, filters, fields, maximum=250):
    access.require(dt, "read")
    if not fields_allowed(dt, set(fields) | set(filters)):
        store.deny()
    items = frappe.get_list(
        dt, filters=filters, fields=fields, order_by="name", limit_page_length=maximum + 1
    )
    if len(items) > maximum:
        raise TooMany()
    return items


def _orders(company, department, days, start, end):
    board = order_quality.get_board(company, department, days=days)
    if board.get("limit_exceeded"):
        raise TooMany()
    if (board["company"], board["department"], board["start"], board["end"]) != (
        company,
        department,
        start,
        end,
    ):
        raise ValueError("range changed")
    if board["analysis"] is None:
        store.deny()
    return rules.orders(board["rows"])


def _workload(company, department, start, end):
    store.scope("09/02", company, department)
    for dt, fields in ((metrics.RUN, metrics.RUN_FIELDS), (metrics.TASK, metrics.TASK_FIELDS)):
        access.require(dt, "read")
        if not fields_allowed(dt, set(fields)):
            store.deny()
    runs = metrics.actual(company, department, start, end)
    people = {r["actor"] for r in runs}
    names = {}
    if (
        people
        and access.can("User", "read")
        and "full_name" in access.fields("User", ("full_name",))
    ):
        for person in frappe.get_list(
            "User",
            filters={"name": ["in", sorted(people)]},
            fields=["name", "full_name"],
            limit_page_length=0,
        ):
            if person.full_name and person.full_name != person.name and "@" not in person.full_name:
                names[person.name] = person.full_name
    return rules.workload(runs, names)


def _outcomes(company, department, start, now):
    history.access()
    base = dict(company=company, department=department, docstatus=1, status="Completed")
    finals = _rows(
        tasks.TASK,
        dict(base, stage="Final", assessed_at=["between", [start + " 00:00:00", str(now)]]),
        ["name", "patient", "patient_encounter", "inpatient_record", "assessment_template"],
        100,
    )
    groups = {}
    reviews = []
    for final in finals:
        key = (
            "ip:" + final.inpatient_record
            if final.inpatient_record
            else "pe:" + (final.patient_encounter or "")
        )
        visit = "inpatient_record" if final.inpatient_record else "patient_encounter"
        group = (final.patient, key, final.assessment_template)
        if group not in groups:
            # Earlier baselines may precede the reporting window. Keep the original
            # scoring signature, including the exact course and applicable items.
            criteria = {
                **base,
                visit: key[3:],
                "patient": final.patient,
                "stage": ["in", ["Initial", "Final"]],
                "assessment_template": final.assessment_template,
            }
            observations = []
            for item in _rows(tasks.TASK, criteria, ["name"], 100):
                observed = progress._observe(item.name, final.patient, company, key, False)
                if observed:
                    observations.append(observed)
            groups[group] = scoring.series(observations)
        series = groups[group]
        episode = next(
            (g["_course"] for g in series if any(p["name"] == final.name for p in g["points"])),
            None,
        )
        if not episode:
            reviews.append(None)
            continue
        course, _, _ = episodes.read_episode(episode)
        if (course.patient, course.company, course.encounter_key) != (final.patient, company, key):
            store.deny()
        reviews.append(
            interim_rules.comparison(series, final.name, episode, course, now, stage="Final")
        )
    return rules.outcomes(reviews)


def _outpatient_nodes(company, department, start, end):
    # This reporting projection has no detail route. Require access to the
    # linked native sources even for aggregate counts, never permit plan edits.
    visits.access()
    if not visits.readable(visits.PE) or not fields_allowed(
        visits.PE, {"status", "encounter_date", "encounter_time"}
    ):
        store.deny()
    visits_query = tasks._query_for(visits.PE, frappe.session.user)
    patients_query = tasks._query_for("Patient", frappe.session.user)
    # A contact may have been completed early, before the window. Include the
    # prior due dates in the timeline even when no current due date remains.
    first = date.fromisoformat(start)
    days = (date.fromisoformat(end) - first).days + 1
    scheduled = "|".join(str(first + timedelta(days=i)) for i in range(days))
    plans = frappe.db.sql(
        f"""
        select f.name, f.patient, f.encounter, f.episode, f.status, f.due_on
        from `tabRehab Outpatient Followup` f
        join `tabPatient Encounter` e on e.name=f.encounter and e.patient=f.patient and e.company=f.company
        join `tabRehab Patient Episode` c on c.name=f.episode and c.patient=f.patient and c.company=f.company
        where f.company=%s and e.medical_department=%s and e.docstatus!=2
        and c.status='Closed' and c.closed_at is not null and c.encounter_key=concat('pe:',e.name)
        and f.status!='Draft' and (f.due_on between %s and %s
            or json_extract(f.events_json, '$[*].due_on') regexp %s)
        and e.name in ({visits_query}) and e.patient in ({patients_query})
        order by f.name limit 251""",
        (company, department, start, end, scheduled),
        as_dict=True,
    )
    if len(plans) > 250:
        raise TooMany()
    nodes = []
    for plan in plans:
        encounter = visits.checked("pe:" + plan.encounter)
        if encounter.status == "Cancelled" or not visits.occurred(encounter):
            continue
        if (encounter.patient, encounter.company, encounter.medical_department) != (
            plan.patient,
            company,
            department,
        ):
            store.deny()
        course, _, _ = episodes.read_episode(plan.episode)
        if (course.patient, course.company, course.encounter_key) != (
            plan.patient,
            company,
            "pe:" + plan.encounter,
        ):
            store.deny()
        events = json.loads(
            frappe.db.get_value("Rehab Outpatient Followup", plan.name, "events_json") or "[]"
        )
        nodes.extend(
            rules.outpatient_nodes(events, plan.status, str(plan.due_on) if plan.due_on else None)
        )
    return nodes


def _inpatient_nodes(company, department, start, end):
    discharge.access()
    rows = _rows(
        discharge.TASK,
        dict(
            company=company,
            department=department,
            due_on=["between", [start, end]],
            status=["in", ["Completed", "Not Completed", "Pending"]],
        ),
        ["name"],
    )
    nodes = []
    plans = {}
    for item in rows:
        task = discharge.read(discharge.TASK, item.name)
        if task.followup_plan not in plans:
            plan = discharge.read(discharge.PLAN, task.followup_plan)
            discharge.check_source(plan)
            plans[plan.name] = plan
        plan = plans[task.followup_plan]
        if (plan.patient, plan.company, plan.department, plan.inpatient_record) != (
            task.patient,
            company,
            department,
            task.inpatient_record,
        ):
            store.deny()
        if task.status == "Completed":
            record = discharge.read(discharge.RECORD, task.completed_record)
            if (
                record.status,
                record.outcome,
                record.followup_task,
                record.patient,
                record.company,
                record.followup_plan,
            ) != (
                "Submitted",
                "Completed",
                task.name,
                task.patient,
                company,
                plan.name,
            ) or record.content_digest != discharge.record_digest(record):
                raise ValueError("unverified contact")
        nodes.append((str(task.due_on), task.status))
    return nodes


def _window(company, department, days):
    scope = summary._operations_scope()
    if not {LEAD, summary.ADMIN}.intersection(summary._jobs()):
        store.deny()
    company, department = access.text(company), access.text(department)
    if scope and (company, department) != tuple(scope):
        store.deny()
    store.scope("09/01", company, department)
    if str(days) not in ("7", "14", "30"):
        access.fail("请选择近7天、近14天或近30天。")
    now = now_datetime()
    end = str(now.date())
    start = str(now.date() - timedelta(days=int(days) - 1))
    return company, department, start, end, now


@business_whitelist(methods=["GET"])
def get_board(company, department, days=7):
    company, department, start, end, now = _window(company, department, days)
    return access.no_store(
        dict(
            company=company,
            department=department,
            start=start,
            end=end,
            as_of=str(now)[:16],
            timezone=get_system_timezone(),
            orders=_section(lambda: _orders(company, department, days, start, end)),
            workload=_section(lambda: _workload(company, department, start, end)),
            outcomes=_section(lambda: _outcomes(company, department, start, now)),
            outpatient=_section(
                lambda: rules.followups(
                    _outpatient_nodes(company, department, start, end), start, end
                )
            ),
            inpatient=_section(
                lambda: rules.followups(
                    _inpatient_nodes(company, department, start, end), start, end
                )
            ),
        )
    )


@business_whitelist(methods=["GET"])
def get_flow(company, department, days=7):
    from rehab.department_flow import flow

    company, department, start, end, now = _window(company, department, days)
    return access.no_store(
        dict(
            company=company,
            department=department,
            start=start,
            end=end,
            as_of=str(now)[:16],
            timezone=get_system_timezone(),
            stages=flow(company, department, start, end, now),
        )
    )
