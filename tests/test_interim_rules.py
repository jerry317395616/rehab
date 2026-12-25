from datetime import datetime

from rehab.interim_rules import comparison, link_candidate, schedule


now = datetime(2026, 12, 15, 15, 30)
course = dict(status="Active", starts_on="2026-12-03", ends_on="2026-12-31")
plan = dict(
    status="Effective",
    name="P",
    content=dict(
        review_on="2026-12-15",
        ends_on="2026-12-27",
        items=[
            dict(review_on="2026-12-14"),
            dict(review_on="2026-12-15"),
            dict(review_on="2026-12-20"),
            {},
        ],
    ),
)


def task(name="a", **kw):
    return dict(dict(stage="Interim", status="Completed", name=name, assessed_at=now), **kw)


def test_suggest_one_visible_active_course_only_for_unlinked_in_window_assessments():
    row = dict(course, name="E", encounter_key="pe:1")
    initial = task(stage="Initial")
    assert link_candidate(initial, [row, dict(row, status="Closed")], set(), now) == "E"
    assert not link_candidate(initial, [row], {"a"}, now)
    assert not link_candidate(initial, [row, dict(row, name="B")], set(), now)
    assert not link_candidate(initial, [dict(row, ends_on=None)], set(), now)
    for at in (None, "bad", "2026-12-02", "2026-12-15 15:31"):
        assert not link_candidate(task(assessed_at=at), [row], set(), now)
    pending = task(status="Assigned", assessed_at=None, due_date="2026-12-31")
    assert link_candidate(pending, [row], set(), now) == "E"
    assert not link_candidate(dict(pending, due_date="2027-01-01"), [row], set(), now)
    assert not link_candidate(dict(pending, stage="Initial"), [row], set(), now)
    assert not link_candidate(pending, [dict(row, encounter_key="ip:1")], set(), now)


def agenda(rows, linked=("a",), focus=course):
    return schedule(focus, [plan], rows, dict(assessments=linked), now)


def test_nodes_merge_by_day_and_keep_scope():
    result = agenda([task("foreign"), task(status="In Progress")])
    assert result["reports"] == []
    assert result["pending"] == ["a"]
    assert [(n["remaining"], n["lines"], n["candidate"]) for n in result["nodes"]] == [
        (-1, [1], None),
        (0, [0, 2], None),
        (5, [3], None),
    ]


def test_only_verified_dates_in_current_course_can_supply_evidence():
    for report in [
        task(stage="Final"),
        task(stage="Initial"),
        task("unlinked"),
        task(status="Cancelled"),
        task(assessed_at="2026-12-15 15:31:00"),
        task(assessed_at="2026-12-01"),
        task(assessed_at=None),
        task(assessed_at="invalid"),
    ]:
        assert not agenda([report])["reports"]
    nodes = agenda([task()])["nodes"]
    assert {r["remaining"]: r["candidate"] for r in nodes} == {0: "a", -1: "a", 5: None}
    assert agenda([task()], focus=dict(course, ends_on="2026-12-14"))["reports"] == []
    assert not any(n["candidate"] for n in agenda([task(assessed_at="2026-12-12")])["nodes"])


def test_no_false_no_record_or_closed_reminders():
    assert schedule(course, [plan], None, {}, now) is None
    assert schedule(course, [plan], [], None, now) is None
    assert agenda([task()], focus=dict(course, status="Closed"))["nodes"] == []
    for state in ("Suspended", "Exited", "Superseded", "Pending Review", "Draft", "Completed"):
        assert (
            schedule(course, [dict(plan, status=state)], [], dict(assessments=[]), now)["nodes"]
            == []
        )


def point(name, day, score, stage="Interim"):
    return dict(name=name, at=f"2026-12-{day:02} 11:00:00", score=score, stage=stage)


def test_do_not_use_later_scores_zero_or_another_series_as_baseline():
    group = dict(
        _course="C",
        direction="HigherWorse",
        title="量表",
        fingerprint="v1",
        points=[
            point("early", 1, 8, "Initial"),
            point("base", 3, 6, "Initial"),
            point("prior", 6, 3),
            point("selected", 7, 0),
            point("latest", 11, 4),
        ],
    )
    other = dict(group, points=[point("one", 6, 0, "Initial")], fingerprint="v2")
    view = comparison([other, group], "selected", "C", course, now)
    assert view["current"]["score"] == 0
    assert view["previous"]["name"] == "prior"
    assert view["baseline"]["name"] == "base"
    assert view["direction"] == "HigherWorse"
    assert comparison([group], "selected", "D", course, now) is None
    assert comparison([group], "base", "C", course, now) is None
    one = comparison([other, dict(group, points=[point("only", 9, 0)])], "only", "C", course, now)
    assert one["baseline"] is None and one["previous"] is None


def test_final_is_bound_to_its_course_and_most_recent_prior_baseline():
    from rehab.interim_rules import finals

    final = task(stage="Final")
    assert finals(course, [task(), final], dict(assessments=[]), now) == []
    assert finals(course, [final], dict(assessments=["a"]), now) == ["a"]
    assert (
        finals(
            course, [task(stage="Final", assessed_at="2026-11-01")], dict(assessments=["a"]), now
        )
        == []
    )
    assert finals(course, None, {}, now) is None
    group = dict(
        _course="C",
        title="A",
        direction="HigherBetter",
        fingerprint="v2",
        points=[
            point("a", 3, 3, "Initial"),
            point("b", 5, 0, "Initial"),
            point("mid", 7, 2),
            point("final", 8, 4, "Final"),
            point("new", 9, 5),
        ],
    )
    view = comparison([group], "final", "C", course, now, stage="Final")
    assert view["baseline"]["score"] == 0 and view["previous"]["name"] == "mid"
    assert comparison([group], "mid", "C", course, now, stage="Final") is None


def test_continuation_requires_an_active_window_and_only_future_review_days():
    from rehab.interim_rules import continued_review
    import pytest

    body = dict(plan["content"], starts_on="2026-12-10")
    today = "2026-12-15"
    assert continued_review(None, today, body, course) is None
    assert continued_review("2026-12-27", today, body, course) == "2026-12-27"
    for value in ("2026-12-15", "2026-12-28", "2026-02-30", False, [], "20261220"):
        with pytest.raises(ValueError):
            continued_review(value, today, body, course)
    with pytest.raises(ValueError):
        continued_review("2026-12-17", today, body, dict(course, ends_on="2026-12-16"))
    with pytest.raises(ValueError):
        continued_review(None, today, body, dict(course, starts_on="2026-12-16"))
    for day in ("2026-12-09", "2026-12-28"):
        with pytest.raises(ValueError):
            continued_review(None, day, body, course)


def test_continuation_merges_reminders_without_changing_signed_dates():
    def days(*events, linked=True):
        p = dict(plan, history=list(events))
        agenda = schedule(course, [p], [task()], dict(assessments=["a"] if linked else []), now)
        return {n["day"]: n for n in agenda["nodes"]}

    latest = dict(action="Interim Continued", assessment="a", next_review="2026-12-18")
    earlier = dict(latest, next_review="2026-12-20")
    nodes = days(latest, earlier)
    assert nodes["2026-12-18"]["continued"] and nodes["2026-12-18"]["lines"] == []
    assert not nodes["2026-12-20"].get("continued")
    assert nodes["2026-12-15"]["lines"] == [0, 2]
    assert days(earlier)["2026-12-20"]["lines"] == [3]
    assert days(earlier)["2026-12-20"]["continued"]
    assert "2026-12-18" not in days(latest, linked=False)
    assert "2026-12-18" not in days(dict(action="Interim Continued", restricted=True), latest)
