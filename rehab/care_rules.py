"""Versioned clinical form rules; clinical content is supplied and reviewed by the hospital."""
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation
import json
import re

from rehab.assessment_rules import digest, validate_note

KINDS = ("TCM", "Nursing")
TYPES = ("Text", "Number", "Choice", "Check", "Acupoints")
_operation = ContextVar("rehab_care_operation", default=None)


@contextmanager
def care_operation(value):
    token = _operation.set(value)
    try:
        yield
    finally:
        _operation.reset(token)


def operation():
    return _operation.get()


def finite_number(value, label):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError(f"{label}须为有限数值。")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{label}须为有限数值。") from None
    if not number.is_finite() or abs(number) > Decimal("1000000000"):
        raise ValueError(f"{label}超出可记录范围。")
    return number


def build_schema(template):
    kind = template.get("kind")
    if kind not in KINDS:
        raise ValueError("请选择中医治疗或护理表单。")
    rows = template.get("form_fields") or []
    if not 1 <= len(rows) <= 100:
        raise ValueError("表单须包含 1 至 100 个专项记录字段。")
    fields, seen = [], set()
    for index, row in enumerate(rows, 1):
        key = row.get("field_key") or f"f{index:03d}"
        if not re.fullmatch(r"f\d{3}", key) or key in seen:
            raise ValueError("表单字段编号重复或无效。")
        seen.add(key)
        label = validate_note(row.get("field_label") or "", "字段名称", required=True, maximum=120)
        field_type = row.get("value_type")
        if field_type not in TYPES:
            raise ValueError("表单包含不支持的字段类型。")
        options = [option.strip() for option in (row.get("choices") or "").splitlines() if option.strip()]
        if field_type == "Choice" and (not 1 <= len(options) <= 100 or len(options) != len(set(options))):
            raise ValueError("单选字段须提供 1 至 100 个不重复选项，每行一个。")
        if any(len(option) > 200 for option in options):
            raise ValueError("单个选项不能超过 200 字符。")
        bounds = {}
        if field_type == "Number" and row.get("use_bounds"):
            low = finite_number(row.get("minimum_value"), label + "下限")
            high = finite_number(row.get("maximum_value"), label + "上限")
            if low > high:
                raise ValueError("数值下限不能大于上限。")
            bounds = {"minimum": str(low), "maximum": str(high)}
        fields.append({"key": key, "label": label, "type": field_type,
            "required": bool(row.get("is_required")), "unit": validate_note(row.get("unit") or "", "单位", maximum=40),
            "options": options if field_type == "Choice" else [], **bounds})
    return {"algorithm": "clinical-form-v1", "kind": kind, "template_title": template.get("template_title"),
            "therapy_type": template.get("therapy_type"), "category": template.get("category"), "fields": fields}


def normalize_answers(schema, answers, complete=False):
    if not isinstance(answers, dict) or set(answers) - {row["key"] for row in schema["fields"]}:
        raise ValueError("记录内容包含表单版本以外的字段。")
    result = {}
    for field in schema["fields"]:
        value = answers.get(field["key"])
        empty = value is None or value == "" or value == []
        if empty:
            if complete and field["required"]:
                raise ValueError(f"请填写{field['label']}。")
            result[field["key"]] = None
            continue
        if field["type"] == "Number":
            number = finite_number(value, field["label"])
            if "minimum" in field and not Decimal(field["minimum"]) <= number <= Decimal(field["maximum"]):
                raise ValueError(f"{field['label']}不在院方配置的数值范围内。")
            result[field["key"]] = str(number)
        elif field["type"] == "Check":
            if type(value) not in (bool, int) or value not in (0, 1):
                raise ValueError(f"{field['label']}须明确选择是或否。")
            result[field["key"]] = int(value)
        elif field["type"] == "Choice":
            if not isinstance(value, str) or value not in field["options"]:
                raise ValueError(f"{field['label']}不在表单选项内。")
            result[field["key"]] = value
        elif field["type"] == "Acupoints":
            if not isinstance(value, list) or len(value) > 100 or any(not isinstance(v, str) or not v or len(v) > 140 for v in value):
                raise ValueError("每项穴位选择最多 100 个有效词条。")
            if len(value) != len(set(value)):
                raise ValueError("同一字段内不能重复选择穴位。")
            result[field["key"]] = list(value)
        else:
            result[field["key"]] = validate_note(value, field["label"], maximum=4000)
            if complete and field["required"] and not result[field["key"]]:
                raise ValueError(f"请填写{field['label']}。")
    return result


def point_writeback(fields, answers, chosen, finalize):
    keys = [field["key"] for field in fields if field["type"] == "Acupoints"]
    allowed = list(dict.fromkeys(row["point"] for row in chosen))
    answers = dict(answers)
    if len(keys) == 1 and keys[0] not in answers and allowed:
        answers[keys[0]] = allowed
    used = set()
    for key in keys:
        points = answers.get(key)
        if points in (None, []):
            continue
        if not isinstance(points, list) or any(not isinstance(point, str) or point not in allowed for point in points):
            raise ValueError("实际穴位须来自本次已核对的选点结果。")
        used.update(points)
    if finalize and keys and set(allowed) != used:
        raise ValueError("请将本次已核对的穴位全部写入对应治疗记录字段。")
    return answers


def parse_object(value, label="记录内容"):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            raise ValueError(f"{label}不是有效数据。") from None
    if not isinstance(value, dict):
        raise ValueError(f"{label}须为对象。")
    return value


def record_digest(record):
    schema=record.get('record_schema')
    if schema not in (None,'','clinical-record-v2'):raise ValueError('执行记录内容版本无效。')
    if not schema and (record.get('care_course') or record.get('course_session_index')):
        raise ValueError('旧执行记录不包含疗程关联，不能补写后继续使用原摘要。')
    values = {key: record.get(key) for key in (
        "treatment_task", "nursing_task", "patient", "company", "therapy_type", "kind", "template",
        "template_digest", "schema_snapshot", "answers_json", "point_snapshots", "outcome", "adverse_event",
        "adverse_notes", "actual_start", "actual_end", "recorded_by")}
    for key in ("actual_start", "actual_end"):
        values[key] = str(values[key] or "")
    values["nursing_task"] = values["nursing_task"] or None
    if schema:
        values.update(record_schema=schema,care_course=record.get('care_course') or None,
            course_session_index=int(record.get('course_session_index') or 0))
    return digest(values)


def csv_cell(value):
    text = str(value if value is not None else "")
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r")):
        return "'" + text
    return text
