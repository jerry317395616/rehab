"""Read-only final assessment, clinician-selected excerpts and pre-close checks."""

from rehab import (
    charge_access as access,
    clinical_v8_store as store,
    doctor_pathway as pathway,
    doctor_workstation as doctors,
    episode_check,
    interim_review,
    patient_episode_api as episodes,
    patient_outcome_console as outcome,
    plan_progress,
)
from rehab.assessment_rules import digest
from rehab.function_access import business_whitelist


@business_whitelist(methods=["GET"])
def preview(patient, encounter, episode):
    row = outcome.course(patient, encounter, episode)
    doctors.clinician()
    episodes.require_manage()
    if not doctors.identities(row.company):
        store.deny()
    return access.no_store(
        dict(patient=patient, encounter=encounter, episode=row.name, **episode_check.inspect(row))
    )


@business_whitelist(methods=["GET"])
def final_result(patient, key, episode, assessment):
    return access.no_store(interim_review.review(patient, key, episode, assessment, "Final"))


def _sessions(row, name):
    order = plan_progress._order(row, name)
    sessions = pathway.tracking(row.patient, row.encounter_key, name)["sessions"]
    if sessions is None:
        return None
    if not sessions:
        return []
    project = order["order_items"][0]["therapy_type"]
    return [dict(project=project, name=s["name"], at=s["starts"]) for s in sessions]


def _facts(row, assessment):
    data = interim_review.review(row.patient, row.encounter_key, row.name, assessment, "Final")
    sources = episodes.selected_sources(row.name, row.patient, row.encounter_key)["sources"]
    visible = []
    limited = False
    for name in sorted(sources["orders"]):
        records = pathway.visible(lambda: _sessions(row, name))
        if records is None:
            limited = True
        else:
            visible.extend(records)
    data["sessions"] = sorted(visible, key=lambda r: (r["at"], r["name"]))
    data["limited"] = limited
    data["stamp"] = digest(store.plain(data))
    return data


@business_whitelist(methods=["GET"])
def facts(patient, encounter, episode, assessment):
    row = outcome.course(patient, encounter, episode)
    episodes.require_manage()
    return access.no_store(_facts(row, access.text(assessment)))


def validate_final(row, name):
    task = interim_review.check_source(name, row, lock=True)
    if task.stage != "Final" or task.patient != row.patient or task.company != row.company:
        store.deny()
    store.evidence(
        dict(doctype="Rehab Assessment Task", name=task.name), row.patient, row.encounter_key
    )
    return task


def add_reference(row, payload, reference):
    source = access.payload(reference, {"name", "stamp"})
    task = validate_final(row, access.text(source["name"]))
    if source.get("stamp") != _facts(row, task.name)["stamp"]:
        access.fail("引用的评估、目标或执行资料已变化，请刷新来源后重新核对。")
    # The native case-note contract stores assessment references in patient scope.
    # Explicit episode membership and visit are checked above in addition to it.
    if not any(
        r["section"] == "assessments" and r["name"] == task.name for r in payload["sources"]
    ):
        payload["sources"].append(
            dict(
                section="assessments", scope="patient", name=task.name, modified=str(task.modified)
            )
        )
