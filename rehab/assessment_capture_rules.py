"""Validate a single attested observation against a hospital-approved scale mapping."""

import re
from datetime import datetime
from decimal import Decimal

from rehab.assessment_rules import score_evaluation

IDENTITY = {
    "device",
    "identifier",
    "protocol",
    "firmware",
    "session",
    "task",
    "patient",
    "encounter",
}
CONFIG = {
    "device",
    "company",
    "department",
    "template",
    "identifier",
    "protocol",
    "firmware",
    "gateway",
    "approval",
    "profile_digest",
    "fields",
}


def decimal_value(value):
    if type(value) not in (str, int) or not re.fullmatch(
        r"-?(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,8})?", str(value)
    ):
        raise ValueError("测量值须为十进制字符串或整数。")
    return Decimal(value)


def identifier(value):
    if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}", value):
        raise ValueError("原始记录号无效。")
    return value


def configuration(config, snapshot):
    if (
        not isinstance(config, dict)
        or set(config) != CONFIG
        or any(
            type(config[k]) is not str or not config[k].strip() or len(config[k]) > 140
            for k in CONFIG - {"fields"}
        )
    ):
        raise ValueError("缺少设备身份或院方映射依据。")
    if config["profile_digest"] != (snapshot.get("scoring_profile") or {}).get("content_digest"):
        raise ValueError("映射与量表版本不一致。")
    fields = config["fields"]
    if not isinstance(fields, list) or not 1 <= len(fields) <= 40:
        raise ValueError("须配置 1 至 40 个设备字段。")
    scores = set()
    sources = set()
    for field in fields:
        base = {"source", "label", "unit", "min", "max"}
        if (
            not isinstance(field, dict)
            or set(field) not in (base, base | {"idx", "parameter"})
            or any(
                type(field[k]) is not str or not field[k].strip() or len(field[k]) > 140
                for k in ("label", "unit", "source")
            )
        ):
            raise ValueError("设备字段映射不完整。")
        if field["source"] in sources or decimal_value(field["min"]) > decimal_value(field["max"]):
            raise ValueError("字段重复或上下界不正确。")
        sources.add(field["source"])
        if "idx" in field:
            idx = field["idx"]
            if (
                type(idx) is not int
                or idx in scores
                or not 1 <= idx <= len(snapshot["parameters"])
                or field["unit"] != "分"
            ):
                raise ValueError("仅支持已核对的逐题原始分值，禁止重复计分。")
            q = snapshot["parameters"][idx - 1]
            if (q["idx"], q["parameter"]) != (idx, field["parameter"]) or not q[
                "minimum_score"
            ] <= decimal_value(field["min"]) <= decimal_value(field["max"]) <= q["maximum_score"]:
                raise ValueError("映射题目或分值范围与量表不符。")
            scores.add(idx)
    return fields


def observation(packet, expected, opened, deadline, now, fields):
    if set(packet) != IDENTITY | {"record_id", "captured_at", "measurements"} or any(
        packet[key] != expected[key] for key in IDENTITY
    ):
        raise ValueError("设备身份、协议、任务或就诊不匹配。请重新核对绑定。")
    identifier(packet["record_id"])
    raw = packet["captured_at"]
    if not isinstance(raw, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", raw
    ):
        raise ValueError("采集时间格式无效。")
    try:
        captured = datetime.fromisoformat(raw)
    except ValueError:
        raise ValueError("采集日期无效。") from None
    if not opened <= captured <= now or captured >= deadline:
        raise ValueError("采集时间超出本次接收窗口。")
    values = packet["measurements"]
    if not isinstance(values, dict) or set(values) != {field["source"] for field in fields}:
        raise ValueError("回传字段与批准的映射不一致。")
    rows = []
    for f in fields:
        source = f["source"]
        item = values[source]
        if (
            not isinstance(item, dict)
            or set(item) != {"unit", "value"}
            or item["unit"] != f["unit"]
        ):
            raise ValueError(f"{f['label']}的计量单位或格式不匹配。")
        n = decimal_value(item["value"])
        if not decimal_value(f["min"]) <= n <= decimal_value(f["max"]):
            raise ValueError(f"{f['label']}超出院方配置的接收范围。")
        row = dict(source=source, label=f["label"], unit=f["unit"], value=str(item["value"]))
        if "idx" in f:
            if n != n.to_integral_value():
                raise ValueError("映射到量表题目的分值必须是整数。")
            row.update(idx=f["idx"], parameter=f["parameter"], score=int(n))
        rows.append(row)
    return rows


def merge_scores(snapshot, answers, rows, context):
    patch = {row["idx"]: row["score"] for row in rows if "idx" in row}
    merged = []
    for before in answers:
        item = before.copy()
        if item["idx"] in patch:
            if item["answered"]:
                raise ValueError("对应题目已有评分，不能覆盖原作答。")
            item.update(answered=1, score=patch.pop(item["idx"]))
        merged.append(item)
    if patch:
        raise ValueError("无法匹配量表题目。")
    # Also checks non-contiguous Choices and conditional skips, without discarding answers.
    score_evaluation(snapshot, merged, context=context)
    return merged
