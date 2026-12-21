"""Pure assessment rules: immutable scale snapshots and explicit unanswered scores."""
import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar

ALGORITHM = "sum-integer-v1"
STAGES = ("Initial", "Interim", "Final")
CARE_SETTINGS = ("Outpatient", "Inpatient", "Bedside")
ACTIVE_STATES = ("Assigned", "In Progress")
ASSESSOR_ROLES = ("Rehab Physician", "Rehab Therapist", "Rehab Nurse")
_operation = ContextVar("rehab_assessment_operation", default=None)


@contextmanager
def assessment_operation(operation):
    token = _operation.set(operation)
    try:
        yield
    finally:
        _operation.reset(token)


def current_operation():
    return _operation.get()


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def integer(value, label="评分"):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"{label}必须是整数。")
    if isinstance(value, str):
        if not value or value.strip() != value or not value.lstrip("-").isdigit():
            raise ValueError(f"{label}必须是整数。")
        try:
            value = int(value)
        except ValueError:
            raise ValueError(f"{label}必须是整数。") from None
    if not -100000 <= value <= 100000:
        raise ValueError(f"{label}超出支持范围。")
    return value


def base_snapshot(template):
    minimum = integer(template.get("scale_min"), "量表最低分")
    maximum = integer(template.get("scale_max"), "量表最高分")
    if minimum > maximum:
        raise ValueError("量表最低分不能大于最高分。")
    parameters = template.get("parameters") or []
    if not 1 <= len(parameters) <= 500:
        raise ValueError("评估量表必须包含 1 至 500 项参数。")
    rows = []
    for idx, parameter in enumerate(parameters, 1):
        name = str(parameter.get("assessment_parameter") or "").strip()
        if not name:
            raise ValueError("评估量表存在空参数。")
        rows.append({"idx": idx, "parameter": name, "description": name,
                     "minimum_score": minimum, "maximum_score": maximum})
    return {"template": template.get("name"), "description": template.get("assessment_description") or "",
            "algorithm": ALGORITHM, "scale_min": minimum, "scale_max": maximum, "parameters": rows}


def build_snapshot(template):
    base=base_snapshot(template)
    from rehab.assessment_profile_rules import NATIVE_FIELD,apply_profile
    return apply_profile(base,template[NATIVE_FIELD]) if template.get(NATIVE_FIELD) else base


def snapshot_from_task(task):
    result = {"template": task.get("template_name_snapshot") or task.get("assessment_template"),
            "description": task.get("template_description") or "",
            "algorithm": task.get("score_algorithm"), "scale_min": task.get("scale_min"),
            "scale_max": task.get("scale_max"), "parameters": [
                {key: row.get(key) for key in ("idx", "parameter", "description", "minimum_score", "maximum_score")}
                for row in task.get("responses") or []]}
    from rehab.assessment_profile_rules import ALGORITHM as OPTIONS,profile,score_options
    if task.get('score_algorithm')==OPTIONS:
        result['scoring_profile']=profile(task.get('scoring_profile_json'))
        for out,row in zip(result['parameters'],task.get('responses') or []):out['allowed_scores']=score_options(row)
    return result


def advanced_rules(snapshot):
    return snapshot.get("scoring_profile", {}).get("content", {}).get("rules")


def score_evaluation(snapshot, responses, complete=False, context=None, discard_hidden=False):
    from rehab.assessment_profile_rules import ALGORITHM as OPTIONS,frozen_snapshot
    if snapshot.get('algorithm')==OPTIONS:frozen_snapshot(snapshot)
    parameters = snapshot["parameters"]
    rules = advanced_rules(snapshot)
    if not isinstance(responses, list) or len(responses) != len(parameters):
        raise ValueError("必须提供量表的全部评分项目，未填写项请标记为未答。")
    values = {}
    for response in responses:
        if not isinstance(response, dict) or set(response) - {"idx", "answered", "score"}:
            raise ValueError("评分数据包含无效字段。")
        idx = integer(response.get("idx"), "项目序号")
        if idx in values:
            raise ValueError("评分项目不能重复。")
        answered = response.get("answered")
        if answered not in (0, 1, False, True) or not isinstance(answered, (int, bool)):
            raise ValueError("评分项目必须明确是否已答。")
        if not answered:
            if response.get("score") not in (None, ""):
                raise ValueError("未答项目不能携带评分；零分必须标记为已答。")
            score = None
        else:
            score = integer(response.get("score"))
        values[idx] = {"idx": idx, "answered": int(answered), "score": score}
    if set(values) != {row["idx"] for row in parameters}:
        raise ValueError("评分项目与派工时的量表版本不一致。")
    total, ordered = 0, []
    for parameter in parameters:
        response = values[parameter["idx"]]
        if complete and rules is None and not response["answered"]:
            raise ValueError("请完成全部项目后提交评估。")
        if response["answered"]:
            if not parameter["minimum_score"] <= response["score"] <= parameter["maximum_score"]:
                raise ValueError(f"第 {parameter['idx']} 项评分不在量表范围内。")
            if parameter.get('allowed_scores') and response['score'] not in {o['score'] for o in parameter['allowed_scores']}:
                raise ValueError(f"第 {parameter['idx']} 项必须选择审核版本规定的有效分值。")
            total += response["score"]
        ordered.append(response)
    if rules is not None:
        from rehab.assessment_advanced import evaluate
        result = evaluate(rules, parameters, ordered, complete=complete, context=context, discard_hidden=discard_hidden)
        return ordered, result["total"], result
    return ordered, total, None


def score_responses(snapshot, responses, complete=False):
    ordered, total, _ = score_evaluation(snapshot, responses, complete=complete)
    return ordered, total


def total_bounds(snapshot):
    rules = advanced_rules(snapshot)
    parameters = snapshot["parameters"]
    if rules is not None:
        from rehab.assessment_advanced import bounds
        return tuple(map(int, bounds(rules, parameters)["total"]))
    return tuple(sum(row[field] for row in parameters) for field in ("minimum_score", "maximum_score"))


def named_answers(snapshot, values):
    return [dict(idx=row["idx"], answered=values.get(row["parameter"]) is not None, score=values.get(row["parameter"]))
            for row in snapshot["parameters"]]


def run_rule_cases(snapshot):
    from rehab.assessment_advanced import normalize_context

    result = []
    for case in (advanced_rules(snapshot) or {}).get("cases", []):
        try:
            _, total, details = score_evaluation(snapshot, named_answers(snapshot, case["answers"]),
                                                 context=normalize_context(case["context"]))
            state = "Complete" if details["ready"] else "Incomplete"
            grade = (details["grades"].get("total") or {}).get("label")
            result.append(dict(label=case["label"], state=state, total=total, grade=grade, passes=(
                state == case["expected_state"] and (case["expected_total"] is None or total == case["expected_total"]) and
                (not case["expected_grade"] or grade == case["expected_grade"])
            )))
        except ValueError as error:
            result.append(dict(label=case["label"], state="Rejected", error=str(error), passes=case["expected_state"] == "Rejected"))
    return result


def problem_diagnosis(problem, confirm):
    """Keep physician-entered terms separate from the visit diagnosis and scale interpretation."""
    result = {}
    for key, label, limit in (("rehab_diagnosis", "康复诊断", 160), ("diagnosis_code", "院内诊断编码", 40)):
        value = validate_note(problem.get(key, ""), label, False, limit)
        if value:
            if not value.isprintable():
                raise ValueError(f"{label}须为单行文本。")
            result[key] = value
    if confirm and result.get("diagnosis_code") and not result.get("rehab_diagnosis"):
        raise ValueError("已填写院内诊断编码，请补充康复诊断名称或清空编码。")
    return result


def validate_note(value, label, required=False, maximum=10000):
    if not isinstance(value, str):
        raise ValueError(f"{label}必须为文本。")
    value = value.strip()
    if (required and not value) or len(value) > maximum:
        raise ValueError(f"请填写有效的{label}，最多 {maximum} 个字符。")
    return value
