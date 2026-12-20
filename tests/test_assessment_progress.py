"""Pure comparison cases. The fixture is a synthetic test, never clinical data."""

import json
from pathlib import Path

import pytest

from rehab.assessment_profile_rules import SCHEMA, apply_profile, exported
from rehab.assessment_rules import base_snapshot, digest, named_answers, score_evaluation
from rehab.assessment_progress_rules import observation, series

DEMO = json.loads(
    (Path(__file__).parent / "fixtures/assessment-progress-demo.json").read_text(encoding="utf8")
)


def point(
    index=0,
    direction="HigherBetter",
    visit="ip:TEST",
    course="Test",
    version=2,
    zeros=False,
    missing=False,
):
    cfg = DEMO
    base = base_snapshot(
        dict(
            name=cfg["title"],
            scale_min=cfg["min"],
            scale_max=cfg["max"],
            parameters=[dict(assessment_parameter=name) for name in cfg["labels"]],
        )
    )
    items = [
        dict(
            idx=i,
            parameter=r["parameter"],
            description=r["parameter"],
            kind="Range",
            minimum=0,
            maximum=20,
            options=[],
        )
        for i, r in enumerate(base["parameters"], 1)
    ]
    content = dict(
        schema=SCHEMA,
        title=cfg["title"],
        source_reference=cfg["purpose"],
        base_snapshot=base,
        base_digest=digest(base),
        items=items,
        rules=dict(cfg["rules"], direction=direction, missing="Available", minimum_answered=5),
    )
    snapshot = apply_profile(base, exported(content, "fixture", version))
    case = cfg["cases"][index]
    answers = dict.fromkeys(cfg["labels"], 0) if zeros else dict(zip(cfg["labels"], case["values"]))
    if missing:
        answers.pop(cfg["labels"][0])
    rows, total, result = score_evaluation(
        snapshot,
        named_answers(snapshot, answers),
        complete=True,
        context={"care": "Inpatient", "stage": case["stage"], "age": 55},
    )
    if not zeros and not missing:
        assert total == case["total"]
    for r, t in zip(rows, result["trace"]):
        r.update(parameter=t["item"], answer_state=t["state"])
    record = dict(
        name=f"case-{index}",
        template=cfg["title"],
        stage=case["stage"],
        record_digest="demo",
        template_digest=digest(snapshot),
        total_score=total,
        assessed_at="2026-" + case["day"] + " 10:00:00",
        submitted_by="staff",
        conclusion="",
        recommendations="",
        rule_result=result,
        responses=rows,
    )
    return observation(record, snapshot, "fixture", visit, course)


def test_frozen_rule_fixture_in_chronological_order():
    (group,) = series([point(i) for i in [1, 0, 4, 2, 3]])
    assert [p["score"] for p in group["points"]] == [52, 64, 71, 71, 85]
    assert group["delta"] == DEMO["expected"]["delta"]
    assert group["change"] == DEMO["expected"]["change"]
    assert group["points"][0]["dimensions"] == DEMO["cases"][0]["values"]
    assert group["axes"][0] == dict(label="上肢活动", low=0, high=20)


@pytest.mark.parametrize(
    "direction,expected",
    [("HigherBetter", "改善"), ("HigherWorse", "下降"), ("Descriptive", "仅显示分差")],
)
def test_direction_is_taken_from_frozen_rules(direction, expected):
    (g,) = series([point(0, direction, zeros=True), point(4, direction)])
    assert g["change"] == expected and g["delta"] == 85


@pytest.mark.parametrize(
    "change",
    [
        dict(version=3),
        dict(visit="ip:OTHER"),
        dict(course="another"),
        dict(direction="Descriptive"),
        dict(missing=True),
    ],
)
def test_split_when_records_not_comparable(change):
    groups = series([point(), point(4, **change)])
    assert len(groups) == 2 and all(g["delta"] is None for g in groups)


def test_missing_dimension_is_not_zero():
    (g,) = series([point(missing=True)])
    assert g["points"][0]["dimensions"][0] is None
    assert g["points"][0]["items"][0]["value"] is None
    assert point(zeros=True)["point"]["dimensions"][0] == 0


def test_time_and_simultaneous_scores():
    rows = [point(i) for i in range(3)]
    rows[0]["point"]["at"] = ""
    rows[1]["point"]["at"] = rows[2]["point"]["at"]
    assert all(len(g["points"]) == 1 and g["warning"] for g in series(rows))


def test_warns_on_decline_since_last_even_if_still_above_baseline():
    prior = point(1)
    prior["point"]["score"] = 90
    (g,) = series([point(), prior, point(4)])
    assert g["change"] == "改善" and "下降" in g["warning"] and "-5" in g["summary"]
