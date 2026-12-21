from datetime import datetime

import pytest

from rehab.treatment_progress import page, progress, queue_actions

NOW = datetime(2026, 12, 21, 10)


def task(status="Scheduled", arrival="Waiting", run=None, **kwargs):
    return progress(
        dict(status=status, ends_at="2026-12-21 10:00:00", actual_execution=run, **kwargs),
        dict(status=arrival, label="已过号" if arrival == "Missed" else arrival),
        NOW,
    )


@pytest.mark.parametrize(
    ("status", "actions"),
    [
        ("Waiting", ["checkin_call", "checkin_present"]),
        ("Called", ["checkin_call", "checkin_present", "checkin_miss"]),
        ("Missed", ["checkin_requeue"]),
        ("Present", []),
        ("Stale", []),
        ("Unknown", []),
        ("Not Arrived", []),
        ("Cancelled", []),
    ],
)
def test_available_transitions(status, actions):
    assert queue_actions(status) == actions


def test_attention_does_not_mutate_progress_or_count_cancellations():
    rows = [
        task(arrival="Missed"),
        task(status="Accepted", run={"status": "Running", "actual_start": "2026-12-21 09:30:00"}),
        task(status="Accepted", run={"status": "Ended"}),
        task(status="Accepted", run={"status": "Interrupted"}),
        task(status="Not Completed"),
        task(status="Cancelled"),
        task(status="Completed", run={"status": "Ended"}),
    ]
    result = page(rows, "Attention", 2, 2)
    assert result["counts"] == dict(
        all=7,
        Arrival=1,
        Claim=0,
        Ready=0,
        Running=1,
        Review=1,
        Completed=1,
        Exception=3,
        Attention=5,
    )
    assert result["total"] == 5
    assert [r["phase"] for r in result["data"]] == ["Review", "Exception"]
    assert rows[0]["flag"] == "已过号"
    assert rows[1]["flag"] == "已超预约结束时间"
    assert page(rows, "Completed", 1, 20)["data"] == [rows[-1]]
    assert not rows[-1]["attention"]


def test_bedside_and_arrival_are_distinct_from_claim_and_execution():
    assert task(arrival=None)["phase"] == "Arrival"
    assert task(arrival=None, care_setting="Bedside")["phase"] == "Claim"
    assert task(status="Accepted", arrival="Present")["phase"] == "Ready"
    assert task(status="Accepted", arrival="Missed")["phase"] == "Arrival"


def test_early_warning_is_scoped_to_current_readiness():
    row = dict(status="Scheduled", ends_at="2026-12-21 11:00:00")
    assert not progress(row, {}, NOW)["attention"]
    row["execution"] = {"order_ready": False}
    assert progress(row, {}, NOW)["flag"] == "医嘱待核对"
    assert page([], "", 1, 20)["counts"]["all"] == 0
