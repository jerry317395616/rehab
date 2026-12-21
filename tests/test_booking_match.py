from datetime import datetime, timedelta

from rehab.booking_match import equipment_sets, indexed_shifts, participants, proposals, resources


def test_multiple_equipment_and_fixed_room():
    rules = dict(
        equipment_types=[dict(type="X", quantity=2), dict(type="Y", quantity=1)],
        equipment_mode="All",
        requires_equipment=True,
    )
    plan = dict(
        resources=[
            dict(resource_type=kind, name=name)
            for name, kind in [
                ("A", "Room"),
                ("B", "Room"),
                ("1", "Equipment"),
                ("2", "Equipment"),
                ("3", "Equipment"),
            ]
        ],
        device_rooms={"A": ["1", "3"], "B": ["1", "2", "3"]},
        rules=rules,
    )
    types = {"1": "X", "2": "X", "3": "Y"}
    assert resources(plan, types) == [("B", ("1", "2", "3"))]
    assert not resources(plan, types, room="A", devices=["2"])
    assert not resources(plan, types, room="foreign")
    assert not resources(plan, types, devices=["hidden"])
    rules["equipment_mode"] = "Any"
    assert resources(plan, types) == [("A", ("3",)), ("B", ("1", "2")), ("B", ("3",))]


def test_required_by_order_and_bound_generation():
    rules = dict(equipment_types=[], requires_equipment=False, equipment_count=3)
    names = [str(n) for n in range(80)]
    assert equipment_sets(rules, names, {}, False) == [()]
    assert len(equipment_sets(rules, names, {}, True, limit=4)) == 4
    plan = dict(resources=[dict(name="R", resource_type="Room")], rules=rules)
    assert resources(plan, {}) == [("R", ())]
    plan["prescription"] = {"equipment": "Required"}
    assert resources(plan, {}) == []


def test_only_route_and_whole_shift_collaborators():
    start = datetime(2026, 12, 28, 8)
    end = start + timedelta(minutes=40)
    history = [dict(revision=1, action="Set", assigned_to="P", effective_from=start)]
    shifts = indexed_shifts(
        [
            dict(therapist=u, starts_at=start, ends_at=until)
            for u, until in (
                ("P", end),
                ("C", end),
                ("D", end - timedelta(minutes=1)),
                ("hidden", end),
            )
        ]
    )

    def choose(therapist="", pinned=(), count=2):
        return participants(history, shifts, start, end, count, ["C", "P", "D"], pinned, therapist)

    assert choose()[1] == [("C",)]
    assert choose(count=1)[1] == [()]
    assert choose(count=3)[2]
    assert choose(therapist="C")[2]
    assert choose(pinned=["hidden"])[2]
    assert choose(pinned=["D"])[2]
    history.append(dict(revision=2, action="Clear", effective_from=start))
    assert choose()[2]


def test_proposal_budget_and_coverage():
    rooms = [("1", ("a",)), ("2", ("b",)), ("3", ("c",))]
    teams = [("A",), ("B",)]
    sample = list(proposals(rooms, teams, 0, 4)) + list(proposals(rooms, teams, 4, 2))
    assert len({(r, t[0]) for r, _, t in sample}) == 6
    assert len(list(proposals(rooms, teams, 0, 999))) == 6


def test_calendar_metrics_merge_parallel_tasks_and_never_disclose_source_documents():
    from rehab.booking_metrics import summarize

    def period(a, b):
        return dict(start_minute=a, end_minute=b)

    def record(a, b, status):
        return dict(
            assigned_to="A",
            status=status,
            patient="private",
            ends_at="2026-12-30 09:00:00",
            **period(a, b),
        )

    day = dict(
        now="2026-12-30 10:00:00",
        date="2026-12-30",
        timezone="Asia/Shanghai",
        records=[
            record(465, 510, "Scheduled"),
            record(480, 510, "Completed"),
            record(540, 570, "Accepted"),
            record(570, 600, "Cancelled"),
            record(600, 630, "Not Completed"),
        ],
        shifts_available=True,
        rows=[dict(key="A", label="治疗师甲", shifts=[period(480, 570), period(540, 600)])],
    )
    summary = summarize(day)
    assert "private" not in str(summary)
    assert summary["totals"] == dict(
        total=5, pending=2, completed=1, cancelled=1, overdue=2, missed=1, issues=3
    )
    row = summary["staff"][0]
    assert (row["shift_minutes"], row["busy_minutes"], row["outside_minutes"], row["load"]) == (
        120,
        75,
        15,
        50,
    )
    day["shifts_available"] = False
    hidden = summarize(day)["staff"][0]
    assert (
        hidden["shift_minutes"] is None
        and hidden["load"] is None
        and hidden["outside_minutes"] is None
    )
