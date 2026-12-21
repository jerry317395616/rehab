from datetime import date, timedelta

from rehab.order_quality_rules import board

TODAY = date(2026, 12, 21)
DAY = timedelta(days=1)
START = TODAY - 6 * DAY


def record(name="A", **changes):
    row = dict(
        name=name,
        patient="hidden patient",
        visit="hidden visit",
        department="dept",
        project="project",
        start=TODAY,
        end=TODAY + 3 * DAY,
        planned=2,
        frequency=True,
        status="Authorized",
        dispatch="pending",
        stop=None,
        confirmation_error=False,
        progress=dict(used=0, remaining=2, reserved=0, completed=0),
    )
    return {**row, **changes}


def flags(**changes):
    data = board([record(**changes)], START, TODAY)
    assert data["analysis"] is None
    return data["rows"][0]["flags"]


def test_validity_window_carry_over_and_unique_order_counts():
    data = board(
        [
            record(start=START - 90 * DAY),
            record("B", start=START - DAY, end=START),
            record("C", start=TODAY + DAY),
            record("D", start=START - 9 * DAY, end=START - DAY),
            record("E", project="second", stop="Stopped"),
        ],
        START,
        TODAY,
        True,
    )
    assert {r["name"] for r in data["rows"]} == {"A", "B", "E"}
    assert "hidden" not in str(data)
    stats = data["analysis"]
    assert stats["carry"] == 2
    assert len(stats["trend"]) == 7
    assert stats["trend"][-1] == dict(date=str(TODAY), total=1, flagged=0)
    assert stats["projects"][0] == dict(project="project", total=2, flagged=2)
    assert sum(p["total"] for p in stats["projects"]) == 3
    assert board([], TODAY, TODAY, True)["analysis"]["trend"] == [
        dict(date=str(TODAY), total=0, flagged=0)
    ]


def test_active_orders_only_overlap_with_matching_patient_visit_and_project():
    other = [
        record("B", end=TODAY),
        record("C", patient="another"),
        record("D", visit="another"),
        record("E", project="another"),
        record("F", status="Pending Review"),
        record("G", stop="Scheduled"),
        record("H", stop="Stopped"),
        record("I", start=START, end=TODAY - DAY),
        record("J", confirmation_error=True),
        record("K", progress=dict(used=2, remaining=0, completed=2, reserved=0)),
    ]
    rows = board([record(), *other], START, TODAY)["rows"]
    assert {r["name"] for r in rows if "overlap" in r["flags"]} == {"A", "B"}


def test_no_rebooking_suggestion_for_closed_invalid_or_fully_occupied_orders():
    assert flags(stop="Stopped") == []
    assert flags(stop="Scheduled") == ["scheduled_stop"]
    assert flags(status="Rejected") == ["rejected"]
    assert flags(status="Pending Review") == ["review", "expiring"]
    assert flags(start=START, end=TODAY - DAY) == ["expired"]
    assert flags(confirmation_error=True) == ["confirmation"]
    assert flags(end=None) == ["invalid"]
    assert flags(frequency=False) == ["invalid"]
    assert flags(visit=None) == ["invalid"]
    assert flags(progress=None) == ["inconsistent"]
    assert flags(progress=dict(used=3, completed=2, reserved=1, remaining=0)) == ["inconsistent"]
    assert (
        flags(dispatch="assigned", progress=dict(used=2, completed=1, reserved=1, remaining=0))
        == []
    )
    assert flags(
        dispatch="assigned", progress=dict(used=1, completed=0, reserved=1, remaining=1)
    ) == ["expiring"]


def test_routing_and_urgency_are_independent_and_stable():
    assert flags(end=TODAY) == ["expiring", "unassigned"]
    assert flags(dispatch="assigned", end=TODAY + 4 * DAY) == ["unbooked"]
    assert flags(dispatch="returned") == ["returned", "expiring"]
    assert flags(dispatch="assigned") == ["expiring", "unbooked"]
