from datetime import datetime, timedelta

from rehab.booking_handoff import blocker, first_assignment, paginate, stage, windows

NOW = datetime(2026, 12, 21, 10)
DAY = timedelta(days=1)
LENGTH = timedelta(minutes=30)


def rule(at, revision=1, person="A", action="Set"):
    return dict(effective_from=at, revision=revision, action=action, assigned_to=person)


def test_later_assignment_is_the_first_candidate_not_order_day():
    later = rule(NOW + 2 * DAY)
    assert list(windows([later], NOW, NOW + 3 * DAY)) == [(NOW + 2 * DAY, later)]
    assert list(windows([later], NOW, NOW + 2 * DAY)) == []
    assert not list(windows([later], NOW, None, target=True))


def test_then_current_assignment_and_higher_revision_win_even_if_effective_earlier():
    a = rule(NOW - DAY)
    b = rule(NOW + 2 * DAY, 2, "B")
    c = rule(NOW + DAY, 3, "C")
    assert list(windows([a, b, c], NOW, None)) == [(NOW, a), (NOW + DAY, c)]
    clear = rule(NOW + DAY, 4, action="Clear")
    assert list(windows([a, b, c, clear], NOW, None)) == [(NOW, a)]
    assert list(windows([a, b, c, clear], NOW + DAY, None)) == []


def test_complete_session_fits_before_stop_and_midnight():
    start = NOW.replace(hour=23, minute=50)
    next_day = (start + DAY).replace(hour=0, minute=0)
    a = rule(start)
    assert list(windows([a], NOW, None, duration=30)) == [(next_day, a)]
    assert not list(windows([a], NOW, next_day, duration=30))
    assert not list(
        windows([a], NOW, None, duration=30, stop=next_day + LENGTH - timedelta(seconds=1))
    )
    assert list(windows([a], NOW, None, duration=30, stop=next_day + LENGTH)) == [(next_day, a)]
    b = rule(next_day, 2, "B")
    assert list(windows([a, b], NOW, None, duration=30)) == [(next_day, b)]


def test_follow_up_is_remaining_work_not_a_duplicate_of_a_reserved_order():
    counts = dict(completed=0, reserved=0, remaining=2)
    assert stage(counts) == "first"
    assert stage(dict(counts, remaining=1, reserved=1)) == "followup"
    assert stage(dict(counts, remaining=1, completed=1)) == "followup"
    assert stage(dict(counts, remaining=0, reserved=2)) == "reserved"
    assert stage(dict(counts, remaining=0, completed=2)) == "completed"
    assert stage(dict(counts, remaining=None)) == "verify"
    assert stage(counts, blocker("Returned", True)) == "blocked"
    assert "组长" in blocker("Pending", True)
    assert "退回" in blocker("Returned", True)
    assert blocker(None, True) is None


def test_stage_filter_and_totals_apply_before_pagination():
    rows = [
        dict(name=i, booking_stage=s)
        for i, s in enumerate(["blocked", "first", "followup", "first"])
    ]
    assert paginate(rows, "", 0, 1, False)["total"] == 3
    assert paginate(rows, "", 0, 1, True)["total"] == 4
    report = paginate(rows, "first", 1, 1, False)
    assert report["total"] == 2
    assert report["stage_counts"] == dict(first=2, followup=1, blocked=1)
    assert report["data"] == [rows[3]]
    assert paginate(rows, "blocked", 0, 2, True)["data"] == [rows[0]]


def test_later_reassignment_survives_invalid_first_team_and_therapist_filter():
    a = dict(rule(NOW), therapy_team="Old")
    b = dict(rule(NOW + DAY, 2, "B"), therapy_team="New")
    points = list(windows([a, b], NOW, None))

    def invalid(row):
        return row["therapy_team"] == "Old"

    assert first_assignment(points, "", invalid) == (NOW + DAY, b, None)
    assert first_assignment(points, "A", invalid)[2]
    assert first_assignment(points, "B", invalid) == (NOW + DAY, b, None)
    assert first_assignment(points, "C", invalid) == (None, None, None)
    assert stage(dict(planned=2, remaining=0, reserved=1, completed=2)) == "verify"
