from copy import deepcopy

import pytest

from rehab.assessment_history_rules import approved_comparisons, previous
from rehab.assessment_profile_rules import SCHEMA, apply_profile, exported, normalize
from rehab.assessment_rules import base_snapshot, digest, named_answers, run_rule_cases, score_evaluation, total_bounds


def configuration():
    base = base_snapshot(dict(name="Demo", scale_min=0, scale_max=3,
                              parameters=[dict(assessment_parameter=name) for name in ("Gate", "Activity", "Other")]))
    items = [dict(idx=i, parameter=row["parameter"], description=row["parameter"], kind="Range",
                  minimum=0, maximum=3, options=[]) for i, row in enumerate(base["parameters"], 1)]
    when = {"care": ["Outpatient"], "stages": ["Initial"], "age_min": 18, "age_max": 80}
    rules = dict(
        applicability=[dict(label="Context A", when=when)],
        missing="Available", minimum_answered=1, total_mode="Dimensions", precision=2,
        questions=[
            dict(item="Activity", reverse=True, weight="0.5", required=False,
                 show_if=dict(item="Gate", operator="gte", score=1),
                 require_if=dict(item="Gate", operator="gte", score=2)),
        ],
        dimensions=[dict(id="activity", label="Activity", items=["Gate", "Activity"], weight="2"),
                    dict(id="other", label="Other", items=["Other"], weight="0.25")],
        bands=[dict(metric="total", min=0, max=5, label="Group A", interpretation="A"),
               dict(metric="total", min=5, max=10, include_min=False, label="Group B", interpretation="B"),
               dict(metric="standard", min=9, max=9, label="Standard A", interpretation="Norm A")],
        norms=[dict(id="normA", label="Norm A", version="2026-A", reference="Synthetic source", when=when,
                    rows=[dict(min=5, max=5, value=9)])],
        cases=[dict(label="boundary", context=dict(care="Outpatient", stage="Initial", age=40),
                    answers=dict(Gate=1, Activity=0), expected_total=5, expected_grade="Group A")],
        comparisons=[dict(version=1, factor="2", offset="-1", reference="Synthetic conversion")],
    )
    return dict(schema=SCHEMA, title="Demo", source_reference="Fixture", base_snapshot=base,
                base_digest=digest(base), items=items, rules=rules)


def snapshot(config):
    return apply_profile(config["base_snapshot"], exported(config, "v2", 2))


def test_scoring_trace_norm_grade_and_skipped_answer():
    frozen = snapshot(configuration())
    ctx = dict(care="Outpatient", stage="Initial", age=40)
    responses = named_answers(frozen, dict(Gate=1, Activity=0))
    _, total, result = score_evaluation(frozen, responses, complete=True, context=ctx)
    assert total == 5
    assert result["trace"][1] == dict(idx=2, item="Activity", state="Answered", required=False, raw=0, transformed=3, weighted="1.5")
    assert result["trace"][2]["state"] == "Unanswered"
    assert result["dimensions"][0]["score"] == "2.5"
    assert result["norm"]["value"] == "9"
    assert result["grades"]["standard"]["label"] == "Standard A"
    assert run_rule_cases(frozen)[0]["passes"]
    assert total_bounds(frozen) == (0, 10)
    with pytest.raises(ValueError, match="已跳过"):
        score_evaluation(frozen, named_answers(frozen, dict(Gate=0, Activity=2)), context=ctx)
    _, total, result = score_evaluation(frozen, named_answers(frozen, dict(Gate=0)), complete=True, context=ctx)
    assert total == 0 and result["trace"][1]["state"] == "Skipped"
    with pytest.raises(ValueError, match="必答"):
        score_evaluation(frozen, named_answers(frozen, dict(Gate=2)), complete=True, context=ctx)
    with pytest.raises(ValueError, match="未匹配"):
        score_evaluation(frozen, responses, context=dict(ctx, age=17))


def test_compile_rejects_forward_conditions_overlap_and_repeat_dimensions():
    config = configuration()
    for change in ("forward", "band", "cohort", "dimension"):
        data = deepcopy(config)
        rules = data["rules"]
        if change == "forward":
            rules["questions"][0]["show_if"]["item"] = "Other"
        if change == "band":
            rules["bands"][1]["include_min"] = True
        if change == "cohort":
            rules["applicability"].append(dict(label="Overlapping age", when=dict(age_min=78)))
        if change == "dimension":
            rules["dimensions"][1]["items"].append("Gate")
        with pytest.raises(ValueError):
            normalize(data)


def test_ruleless_versions_keep_exact_prior_shape():
    config = configuration()
    config.pop("rules")
    frozen = snapshot(config)
    assert "rules" not in frozen["scoring_profile"]["content"]
    assert score_evaluation(frozen, named_answers(frozen, {"Gate": 0}), context=None)[2] is None
    with pytest.raises(ValueError, match="全部"):
        score_evaluation(frozen, named_answers(frozen, {"Gate": 0}), complete=True)


def test_only_explicit_same_encounter_conversion():
    frozen = snapshot(configuration())
    episode=dict(kind="Outpatient", inpatient_record=None, patient_encounter="PE")
    rows = [dict(name="old", company="Clinic", template_digest="old", episode=episode, assessed_at="2026-11-19 09:00:00",
                 submitted_at="", total_score=2, scores=[0, None], scoring_rule={"version": 1}),
            dict(name="new", company="Clinic", template_digest="new", episode=episode, assessed_at="2026-11-19 10:00:00",
                 submitted_at="", total_score=5, scores=[0, 1], scoring_rule={"version": 2})]
    result = approved_comparisons(rows, {"new": frozen})
    assert result["new"]["mapped_prior"] == 3 and result["new"]["difference"] == 2
    rows[0]["episode"] = {**episode, "patient_encounter": "OTHER"}
    assert approved_comparisons(rows, {"new": frozen}) == {}
    rows[1].update(episode=rows[0]["episode"], template_digest="old")
    assert previous(rows, metric=2) == {}


def self_report_config():
    data = configuration()
    data["self_report"] = True
    for item in data["items"]:
        item.update(kind="Choices", minimum=None, maximum=None,
                    options=[dict(label=f"选项{i}", score=i) for i in range(4)])
    return data


def test_self_report_only_accepts_distinct_named_choices():
    with pytest.raises(ValueError, match="自评"):
        normalize(dict(configuration(), self_report=True))
    config = self_report_config()
    config["items"][0]["options"][1]["label"] = "选项0"
    with pytest.raises(ValueError, match="自评"):
        normalize(config)
    with pytest.raises(ValueError, match="自评"):
        normalize(dict(configuration(), self_report=1))


def test_self_report_conditional_recalculation_and_hidden_choice_rejection():
    from rehab.self_report_rules import answer_sheet

    frozen = snapshot(self_report_config())
    context = dict(care="Outpatient", stage="Initial", age=40)
    sheet, answers = answer_sheet(frozen, [0, 2, 1], context)
    assert [i["index"] for i in sheet["items"]] == [0, 2]
    assert sheet["choices"] == [0, None, 1]
    assert answers[1]["answered"] == 0
    assert answers[0]["answered"] == 1 and answers[0]["score"] == 0
    with pytest.raises(ValueError):
        answer_sheet(frozen, [0, 2, 1], context, submit=True)
    for invalid in (True, -1, 4, "0", {"score": 1}):
        with pytest.raises(ValueError):
            answer_sheet(frozen, [invalid, None, 1], context)
    required, _ = answer_sheet(frozen, [2, None, 1], context)
    assert required["items"][1]["required"] and not required["ready"]
    with pytest.raises(ValueError):
        answer_sheet(frozen, [2, None, 1], context, submit=True)
    final, _ = answer_sheet(frozen, [1, 0, 1], context, submit=True)
    assert final["ready"] and "score" not in str(final)
