"""Physician-only summary for one explicitly associated interim assessment."""

from frappe.utils import now_datetime

from rehab import (
    assessment_api,
    assessment_history_sources as history,
    assessment_progress,
    charge_access as access,
    doctor_pathway as pathway,
    doctor_workstation as station,
    goal_followup,
    interim_rules,
    patient_outcome_console as outcome,
)
from rehab.function_access import business_whitelist


def check_source(name, process, *, lock=False):
    task = assessment_api._read_task(name, lock)
    if task.stage in ("Interim", "Final") and (
        task.status != "Completed"
        or task.docstatus != 1
        or assessment_progress._course(task, lock) != process.name
        or not interim_rules.in_window(task.assessed_at, process, now_datetime())
    ):
        access.fail("请先核对复评与当前疗程的关联及评估日期。")
    return task


def _readings(visit, key, episode, assessment):
    rows = []
    for goal in pathway._records(visit, key, episode, "Goal"):
        result = dict(
            name=goal["name"],
            title=goal["title"],
            modified=goal["modified"],
            reading=None,
            restricted=False,
        )
        current = goal.get("evaluation")
        if current and current.get("assessment") == assessment:
            result["reading"] = current
        elif current or goal.get("evaluation_restricted"):
            events = pathway.visible(
                lambda: goal_followup.history(visit.patient, key, episode, goal["name"])
            )
            if events:
                result["reading"] = next(
                    (e for e in events["entries"] if e["assessment"] == assessment), None
                )
            result["restricted"] = not events or events["restricted"]
        rows.append(result)
    return rows


@business_whitelist(methods=["GET"])
def view(patient, key, episode, assessment):
    return access.no_store(review(patient, key, episode, assessment, "Interim"))


def review(patient, key, episode, assessment, stage):
    visit = pathway.course._visit(patient, key)
    station.clinician()
    if not station.identities(visit.company):
        pathway.store.deny()
    process = outcome.course(patient, key, access.text(episode))
    history.access()
    task = check_source(access.text(assessment), process)
    if task.stage != stage or task.patient != patient or task.company != visit.company:
        pathway.store.deny()
    series = assessment_progress._groups(patient, visit.company, key, process.name)
    comparison = interim_rules.comparison(
        series, task.name, process.name, process, now_datetime(), stage=stage
    )
    if not comparison:
        access.fail("评估或疗程关联已变化，请刷新诊疗进程。")
    return dict(
        patient=patient,
        key=key,
        episode=process.name,
        assessment=task.name,
        comparison=comparison,
        goals=_readings(visit, key, process.name, task.name),
    )
