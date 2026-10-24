"""Equipment inspection and downtime rules, independent of Frappe."""
import json
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta

from rehab.assessment_rules import digest, integer, validate_note

operation = ContextVar("rehab_equipment_operation", default=None)


@contextmanager
def equipment_operation(action):
    token = operation.set(action)
    try:
        yield
    finally:
        operation.reset(token)


def checklist(value):
    if isinstance(value, str):
        if len(value) > 20000:
            raise ValueError("巡检清单过长。")
        value = json.loads(value)
    if not isinstance(value, list) or not 1 <= len(value) <= 50:
        raise ValueError("请配置 1 至 50 项巡检内容。")
    result = []
    for i, row in enumerate(value):
        if not isinstance(row, dict):
            raise ValueError("巡检清单格式无效。")
        label = validate_note(row.get("label"), "巡检项目", required=True, maximum=160)
        result.append({"key": f"c{i + 1}", "label": label})
    if len({row["label"] for row in result}) != len(result):
        raise ValueError("巡检项目不能重名。")
    return result


def answers(schema, value):
    if isinstance(value, str):
        if len(value) > 100000:
            raise ValueError("巡检记录过长。")
        value = json.loads(value)
    if not isinstance(value, dict) or set(value) != {row["key"] for row in schema}:
        raise ValueError("须逐项填写本版本巡检清单。")
    result = {}
    for item in schema:
        row = value[item["key"]]
        if not isinstance(row, dict) or row.get("result") not in ("Pass", "Fail", "NA"):
            raise ValueError("请明确选择合格、不合格或不适用。")
        note = validate_note(row.get("note") or "", "巡检说明", required=row["result"] != "Pass", maximum=1000)
        result[item["key"]] = {"result": row["result"], "note": note}
    if all(row["result"] == "NA" for row in result.values()):
        raise ValueError("不能将全部项目标记为不适用。")
    return result, "Failed" if any(row["result"] == "Fail" for row in result.values()) else "Passed"


def cycle_days(value):
    value = integer(value, "巡检间隔天数")
    if not 1 <= value <= 366:
        raise ValueError("巡检间隔须为 1 至 366 天。")
    return value


def overlaps(start, end, unavailable_start, unavailable_end=None):
    return start < (unavailable_end or datetime.max) and end > unavailable_start


def next_due(first_due, days, last_pass=None):
    return max(first_due, last_pass.date() + timedelta(days=cycle_days(days))) if last_pass else first_due


def record_digest(doc):
    keys = ("inspection_plan", "resource", "company", "performed_at", "performed_by", "schema_snapshot", "schema_digest", "answers_json", "result", "notes", "request_key", "request_payload_digest")
    return digest({key: str(doc.get(key) or "") for key in keys})


DEFAULT_CHECKLIST = [
    {"label": "设备标识、外观及附件核对"},
    {"label": "按院内规程检查电源连接和防护条件"},
    {"label": "按厂家说明及院内规程完成使用前功能检查"},
    {"label": "清洁消毒状态及耗材有效期核对"},
    {"label": "检定、校准和维保有效期核对"},
]
