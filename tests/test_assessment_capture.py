from datetime import datetime, timedelta

import pytest
from rehab import assessment_capture_rules as rules

TIME = datetime(2026, 12, 20, 9)
IDENTITY = {key: key for key in rules.IDENTITY}
ITEM = dict(source="q", label="合成指标", unit="分", idx=1, parameter="题甲", min=0, max=4)
RAW = dict(source="val", label="原值", unit="u", min=-1, max=20)
SHEET = {
    "parameters": [
        dict(
            idx=1,
            parameter="题甲",
            minimum_score=0,
            maximum_score=4,
            allowed_scores=[{"score": 0}, {"score": 4}],
        )
    ],
    "scoring_profile": {"content_digest": "demo", "content": {}},
}
CONFIG = {k: k for k in rules.CONFIG} | dict(profile_digest="demo", fields=[ITEM, RAW])
PACKET = dict(
    IDENTITY,
    record_id="sample-1",
    captured_at=str(TIME),
    measurements={"q": {"value": 0, "unit": "分"}, "val": {"value": "-0.500", "unit": "u"}},
)


def parse(**changes):
    return rules.observation(
        PACKET | changes,
        IDENTITY,
        TIME,
        TIME + timedelta(minutes=15),
        TIME + timedelta(minutes=5),
        rules.configuration(CONFIG, SHEET),
    )


def test_decimal_precision_and_score_zero():
    rows = parse()
    assert rows[1]["value"] == "-0.500" and "score" not in rows[1]
    before = [dict(idx=1, answered=0, score=None)]
    new = rules.merge_scores(SHEET, before, rows, None)
    assert new == [dict(idx=1, answered=1, score=0)]
    assert before[0]["score"] is None
    with pytest.raises(ValueError, match="覆盖"):
        rules.merge_scores(SHEET, new, rows, None)
    with pytest.raises(ValueError, match="有效分值"):
        rules.merge_scores(SHEET, before, [dict(idx=1, score=2)], None)


@pytest.mark.parametrize("key", sorted(rules.IDENTITY))
def test_guard_all_binding_fields(key):
    with pytest.raises(ValueError):
        parse(**{key: "mismatch"})


@pytest.mark.parametrize(
    "value", [True, None, "1e0", "nan", "0.123456789", "3.5", 2.0, -1, "5", " 1", "0.5", [], {}]
)
def test_invalid_integer_samples(value):
    with pytest.raises(ValueError):
        parse(measurements=PACKET["measurements"] | {"q": dict(value=value, unit="分")})


@pytest.mark.parametrize(
    "bad",
    [
        "2026-12-20 08:59:59",
        "2026-12-20 09:05:01",
        "2026-02-30 09:00:01",
        "bad",
        "2026-12-20T09:00:00Z",
    ],
)
def test_timestamp_bounds(bad):
    with pytest.raises(ValueError):
        parse(captured_at=bad)


def test_protocol_rejects_partial_unknown_and_wrong_units():
    for delta in (
        dict(record_id=""),
        dict(debug=True),
        dict(measurements={"q": {"value": 2, "unit": "分"}}),
        dict(measurements=PACKET["measurements"] | {"val": {"value": "0", "unit": "other"}}),
    ):
        with pytest.raises(ValueError):
            parse(**delta)
    for fields in (
        [ITEM, ITEM],
        [dict(ITEM, idx=True)],
        [dict(ITEM, parameter="题乙")],
        [dict(ITEM, max=8)],
        [dict(ITEM, unit="u")],
        [dict(ITEM, formula="calc")],
    ):
        with pytest.raises(ValueError):
            rules.configuration(dict(CONFIG, fields=fields), SHEET)
    with pytest.raises(ValueError):
        rules.configuration(dict(CONFIG, profile_digest="old"), SHEET)
