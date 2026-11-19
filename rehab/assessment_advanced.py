"""Deterministic, versioned scale rules. Persist only JSON-safe clinical facts."""

from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from itertools import combinations
import re

ROUNDING = {"HalfUp": ROUND_HALF_UP, "Floor": ROUND_FLOOR, "Ceiling": ROUND_CEILING}
OPERATORS = {"eq": lambda a, b: a == b, "ne": lambda a, b: a != b,
             "lt": lambda a, b: a < b, "lte": lambda a, b: a <= b,
             "gt": lambda a, b: a > b, "gte": lambda a, b: a >= b}
CARE = ("Outpatient", "Inpatient", "Bedside")
STAGES = ("Initial", "Interim", "Final")


def structure(data, fields, label):
    if not isinstance(data, dict) or set(data) - set(fields.split()):
        raise ValueError(f"{label}包含无效字段。")
    return data


def rows(data, limit, label):
    if not isinstance(data, list) or len(data) > limit:
        raise ValueError(f"{label}最多 {limit} 条。")
    if any(not isinstance(row, dict) for row in data):
        raise ValueError(f"{label}格式无效。")
    return data


def text(value, label, limit=140, blank=False):
    if not isinstance(value, str) or len(value) > limit or "\x00" in value or (not blank and not value.strip()):
        raise ValueError(f"{label}无效。")
    return value.strip()


def number(value, label, lower=-100000, upper=100000):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError(f"{label}须为有效数值。")
    representation = str(value)
    if not re.fullmatch(r"-?\d{1,12}(?:\.\d{1,4})?", representation):
        raise ValueError(f"{label}最多支持 4 位小数。")
    try:
        parsed = Decimal(representation)
    except InvalidOperation:
        raise ValueError(f"{label}须为有效数值。") from None
    if not lower <= parsed <= upper:
        raise ValueError(f"{label}超出可配置范围。")
    return parsed


def serial(value):
    return "0" if value == 0 else format(value.normalize(), "f")


def choice(value, options, label):
    if not isinstance(value, str) or value not in options:
        raise ValueError(f"{label}无效。")
    return value


def code(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,39}", value):
        raise ValueError(f"{label}须为英文字母开头的编码。")
    return value


def flag(value, label):
    if type(value) is not bool:
        raise ValueError(f"{label}须明确选择。")
    return value


def unique(values, label):
    if len(set(values)) != len(values):
        raise ValueError(f"{label}有重复项。")
    return values


def strings(values, allowed, label, limit=40):
    if not isinstance(values, list) or len(values) > limit:
        raise ValueError(f"{label}无效。")
    return sorted(unique([choice(v, allowed, label) if allowed else text(v, label) for v in values], label))


def age(value):
    if value is None:
        return None
    if type(value) is not int or not 0 <= value <= 150:
        raise ValueError("年龄须为 0 至 150 之间的整岁。")
    return value


def cohort(value):
    value = structure(value, "care stages sexes age_min age_max", "适用条件")
    low, high = age(value.get("age_min")), age(value.get("age_max"))
    if low is not None and high is not None and low > high:
        raise ValueError("适用年龄的起点不能高于终点。")
    return dict(care=strings(value.get("care", []), CARE, "就诊场景"),
                stages=strings(value.get("stages", []), STAGES, "评估阶段"),
                sexes=strings(value.get("sexes", []), None, "登记性别"),
                age_min=low, age_max=high)


def overlaps(a, b):
    for key in ("care", "stages", "sexes"):
        if a[key] and b[key] and not set(a[key]).intersection(b[key]):
            return False
    return all(row["age_min"] is None or other["age_max"] is None or row["age_min"] <= other["age_max"]
               for row, other in ((a, b), (b, a)))


def matches(criteria, context):
    if any(criteria[key] and context.get(field) not in criteria[key]
           for key, field in (("care", "care"), ("stages", "stage"), ("sexes", "sex"))):
        return False
    years = context.get("age")
    return ((criteria["age_min"] is None or years is not None and years >= criteria["age_min"])
            and (criteria["age_max"] is None or years is not None and years <= criteria["age_max"]))


def contexts(rules):
    return [item["when"] for key in ("applicability", "norms") for item in rules[key]]


def source_fields(rules):
    required = set()
    for conditions in contexts(rules):
        if conditions["sexes"]:
            required.add("sex")
        if conditions["age_min"] is not None or conditions["age_max"] is not None:
            required.add("dob")
    return required


def normalize_context(context):
    context = structure(context, "care stage age sex as_of", "评估上下文")
    return dict(care=choice(context.get("care"), CARE, "就诊场景"),
                stage=choice(context.get("stage"), STAGES, "评估阶段"),
                age=age(context.get("age")),
                sex=text(context.get("sex") or "", "登记性别", blank=True),
                as_of=text(context.get("as_of") or "", "年龄计算日期", 20, True))


def applicability(rules, context):
    if not rules["applicability"]:
        return None
    for row in rules["applicability"]:
        if matches(row["when"], context):
            return row["label"]
    raise ValueError("本次就诊场景、评估阶段或患者资料未匹配量表适用条件。")


def condition(value, positions, index):
    if value is None:
        return None
    value = structure(value, "item operator score", "题目条件")
    item = text(value.get("item"), "条件来源题目")
    if item not in positions or positions[item] >= index:
        raise ValueError("显示与必答条件须引用当前题目前面的题目。")
    return dict(item=item, operator=choice(value.get("operator"), OPERATORS, "比较方式"),
                score=serial(number(value.get("score"), "条件分值")))


def limits(start, end, left, right):
    return (start < end or start == end and left and right)


def contains(interval, value):
    low, high = Decimal(interval["min"]), Decimal(interval["max"])
    return ((value >= low if interval["include_min"] else value > low)
            and (value <= high if interval["include_max"] else value < high))


def intervals(values, label):
    result = sorted(values, key=lambda row: (Decimal(row["min"]), not row["include_min"]))
    for previous, current in zip(result, result[1:]):
        end, start = Decimal(previous["max"]), Decimal(current["min"])
        if end > start or end == start and previous["include_max"] and current["include_min"]:
            raise ValueError(f"{label}分段有重叠。")
    return result


def interval(row):
    low, high = number(row.get("min"), "区间起点", -1_000_000_000, 1_000_000_000), number(row.get("max"), "区间终点", -1_000_000_000, 1_000_000_000)
    left, right = flag(row.get("include_min", True), "包含起点"), flag(row.get("include_max", True), "包含终点")
    if not limits(low, high, left, right):
        raise ValueError("分数区间为空或起点大于终点。")
    return dict(min=serial(low), max=serial(high), include_min=left, include_max=right)


def rounding(value, places, mode):
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUNDING[mode])


def expected_total(value):
    if value is None:
        return None
    score = number(value, "预期总分", -1_000_000_000, 1_000_000_000)
    if score != score.to_integral_value():
        raise ValueError("预期总分须为整数。")
    return int(score)


def bounds(rules, parameters):
    item_rules = {q["item"]: q for q in rules["questions"]}
    values = {}
    for item in parameters:
        name = item["parameter"]
        q = item_rules.get(name, {})
        weight = Decimal(q.get("weight", "1"))
        low, high = item["minimum_score"] * weight, item["maximum_score"] * weight
        if q.get("show_if") or not q.get("required", rules["missing"] == "Require"):
            low, high = min(0, low), max(0, high)
        values[name] = (low, high)
    def summed(members):
        return (sum((values[name][0] for name in members), Decimal(0)),
                sum((values[name][1] for name in members), Decimal(0)))
    metrics = {f"dimension:{row['id']}": summed(row["items"]) for row in rules["dimensions"]}
    if rules["total_mode"] == "Dimensions":
        total = tuple(sum((metrics[f"dimension:{r['id']}"][i] * Decimal(r["weight"])
                           for r in rules["dimensions"]), Decimal(0)) for i in (0, 1))
    else:
        total = summed(values)
    metrics = {key: tuple(rounding(v, rules["precision"], rules["rounding"]) for v in pair) for key, pair in metrics.items()}
    metrics["total"] = tuple(rounding(v, 0, rules["rounding"]) for v in total)
    if any(abs(v) > 1_000_000_000 for v in metrics["total"]):
        raise ValueError("配置的总分超出系统支持范围。")
    standards = [Decimal(value["value"]) for norm in rules["norms"] for value in norm["rows"]]
    if standards:
        metrics["standard"] = (min(standards), max(standards))
    return metrics


def normalize(value, parameters):
    value = structure(value, "applicability questions dimensions bands norms missing minimum_answered total_mode rounding precision direction cases comparisons", "量表规则")
    keys = unique([p["parameter"] for p in parameters], "高级规则的题目名称")
    positions = {name: index for index, name in enumerate(keys)}
    result = dict(rounding=choice(value.get("rounding", "HalfUp"), ROUNDING, "舍入方式"),
                  precision=value.get("precision", 2), missing=choice(value.get("missing", "Require"), ("Require", "Available"), "缺答策略"),
                  minimum_answered=value.get("minimum_answered", 1), total_mode=choice(value.get("total_mode", "Items"), ("Items", "Dimensions"), "总分汇总"),
                  direction=choice(value.get("direction", "Descriptive"), ("HigherBetter", "HigherWorse", "Descriptive"), "分值方向"))
    if type(result["precision"]) is not int or not 0 <= result["precision"] <= 4:
        raise ValueError("维度分小数位数须为 0 至 4。")
    if type(result["minimum_answered"]) is not int or not 1 <= result["minimum_answered"] <= len(keys):
        raise ValueError("最低有效作答题数无效。")
    result["applicability"] = [
        dict(label=text(row.get("label"), "适用人群"), when=cohort(row.get("when", {})))
        for row in (structure(item, "label when", "适用人群") for item in rows(value.get("applicability", []), 40, "适用人群"))
    ]
    for first, second in combinations(result["applicability"], 2):
        if overlaps(first["when"], second["when"]):
            raise ValueError("适用人群的条件重叠。")
    result["questions"] = []
    for raw in rows(value.get("questions", []), 500, "逐题规则"):
        row = structure(raw, "item reverse weight required show_if require_if", "逐题规则")
        name = choice(row.get("item"), keys, "规则题目")
        result["questions"].append(dict(item=name, reverse=flag(row.get("reverse", False), "反向计分"),
            weight=serial(number(row.get("weight", 1), "题目权重", 0, 100)),
            required=flag(row.get("required", result["missing"] == "Require"), "必答"),
            show_if=condition(row.get("show_if"), positions, positions[name]),
            require_if=condition(row.get("require_if"), positions, positions[name])))
    unique([row["item"] for row in result["questions"]], "逐题规则")
    result["questions"].sort(key=lambda row: positions[row["item"]])
    result["dimensions"] = []
    for raw in rows(value.get("dimensions", []), 50, "维度"):
        row = structure(raw, "id label items weight", "维度")
        names = strings(row.get("items", []), keys, "维度题目", 500)
        if not names:
            raise ValueError("每个维度须选择题目。")
        result["dimensions"].append(dict(id=code(row.get("id"), "维度编码"), label=text(row.get("label"), "维度名称"),
            items=names, weight=serial(number(row.get("weight", 1), "维度权重", 0, 100))))
    unique([d["id"] for d in result["dimensions"]], "维度编码")
    if result["total_mode"] == "Dimensions":
        names = unique([name for dim in result["dimensions"] for name in dim["items"]], "参与总分的维度题目")
        if set(names) != set(keys):
            raise ValueError("按维度汇总时，每道题须归入且只归入一个维度。")
    result["norms"] = []
    for raw in rows(value.get("norms", []), 40, "常模"):
        row = structure(raw, "id label version reference when rows", "常模")
        scores = [dict(interval(r), value=serial(number(r.get("value"), "标准分")))
                  for r in (structure(i, "min max include_min include_max value", "常模换算") for i in rows(row.get("rows", []), 500, "常模换算"))]
        if not scores:
            raise ValueError("常模须配置换算行。")
        result["norms"].append(dict(id=code(row.get("id"), "常模编码"), label=text(row.get("label"), "常模名称"),
            version=text(row.get("version"), "常模版本", 80), reference=text(row.get("reference"), "常模来源", 2000),
            when=cohort(row.get("when", {})), rows=intervals(scores, "常模换算")))
    unique([row["id"] for row in result["norms"]], "常模编码")
    for first, second in combinations(result["norms"], 2):
        if overlaps(first["when"], second["when"]):
            raise ValueError("常模人群的条件重叠。")
    ranges = bounds(result, parameters)
    for norm in result["norms"]:
        for entry in norm["rows"]:
            if Decimal(entry["min"]) < ranges["total"][0] or Decimal(entry["max"]) > ranges["total"][1]:
                raise ValueError("常模换算区间超出总分范围。")
    groups = {}
    for raw in rows(value.get("bands", []), 500, "结果分段"):
        row = structure(raw, "metric min max include_min include_max label interpretation", "结果分段")
        metric = choice(row.get("metric", "total"), ranges, "解释指标")
        band = interval(row)
        if Decimal(band["min"]) < ranges[metric][0] or Decimal(band["max"]) > ranges[metric][1]:
            raise ValueError("结果分段超出所选指标的可计分范围。")
        groups.setdefault(metric, []).append(dict(band, metric=metric,
            label=text(row.get("label"), "结果等级"), interpretation=text(row.get("interpretation"), "结果解释", 2000, True)))
    result["bands"] = [band for metric, bands in sorted(groups.items()) for band in intervals(bands, metric)]
    result["comparisons"] = []
    for raw in rows(value.get("comparisons", []), 50, "跨版本换算"):
        row = structure(raw, "version factor offset reference", "跨版本换算")
        version = row.get("version")
        if type(version) is not int or not 1 <= version <= 100:
            raise ValueError("跨版本换算的来源版本无效。")
        factor = number(row.get("factor"), "换算倍数", -100, 100)
        if not factor:
            raise ValueError("跨版本换算的倍数不能为零。")
        result["comparisons"].append(dict(version=version, factor=serial(factor),
            offset=serial(number(row.get("offset", 0), "换算偏移")), reference=text(row.get("reference"), "换算依据", 2000)))
    unique([row["version"] for row in result["comparisons"]], "跨版本来源")
    result["cases"] = []
    for raw in rows(value.get("cases", []), 50, "试算用例"):
        row = structure(raw, "label context answers expected_total expected_grade expected_state", "试算用例")
        answers = row.get("answers", [])
        if not isinstance(answers, dict) or set(answers) - set(keys):
            raise ValueError("试算答案必须引用当前量表的题目。")
        from rehab.assessment_rules import integer
        result["cases"].append(dict(label=text(row.get("label"), "用例名称"), context=normalize_context(row.get("context")),
            answers={name: integer(score) for name, score in answers.items() if score is not None},
            expected_total=expected_total(row.get("expected_total")),
            expected_state=choice(row.get("expected_state", "Complete"), ("Complete", "Incomplete", "Rejected"), "预期状态"),
            expected_grade=text(row.get("expected_grade", ""), "预期总分等级", blank=True)))
    return result


def when(condition, scores):
    if condition is None:
        return True
    value = scores.get(condition["item"])
    return value is not None and OPERATORS[condition["operator"]](Decimal(value), Decimal(condition["score"]))


def evaluate(rules, parameters, answers, complete=False, context=None, discard_hidden=False):
    group = applicability(rules, context) if context is not None else None
    qrules = {row["item"]: row for row in rules["questions"]}
    weights, scores, trace = {}, {}, []
    for item, answer in zip(parameters, answers):
        name = item["parameter"]
        q = qrules.get(name, {})
        shown = when(q.get("show_if"), scores)
        required = shown and bool(q.get("required", rules["missing"] == "Require")
                                  or q.get("require_if") and when(q["require_if"], scores))
        raw = answer["score"]
        if not shown and raw is not None:
            if not discard_hidden:
                raise ValueError(f"第 {item['idx']} 题已跳过，请清空作答。")
            raw = None
        scored = None
        if raw is not None:
            scored = item["minimum_score"] + item["maximum_score"] - raw if q.get("reverse") else raw
            weights[name] = Decimal(scored) * Decimal(q.get("weight", "1"))
        scores[name] = raw
        trace.append(dict(idx=item["idx"], item=name, state="Skipped" if not shown else "Unanswered" if raw is None else "Answered",
                          required=required, raw=raw, transformed=scored, weighted=serial(weights[name]) if name in weights else None))
    blocking = [row["idx"] for row in trace if row["required"] and row["state"] == "Unanswered"]
    ready = not blocking and len(weights) >= rules["minimum_answered"]
    if complete and not ready:
        raise ValueError("请完成必答题并达到最低有效作答题数。")
    dimension_values = {row["id"]: sum((weights.get(item, Decimal(0)) for item in row["items"]), Decimal(0)) for row in rules["dimensions"]}
    dimensions = {key: rounding(value, rules["precision"], rules["rounding"]) for key, value in dimension_values.items()}
    if rules["total_mode"] == "Dimensions":
        exact = sum((dimension_values[row["id"]] * Decimal(row["weight"]) for row in rules["dimensions"]), Decimal(0))
    else:
        exact = sum(weights.values(), Decimal(0))
    total = int(rounding(exact, 0, rules["rounding"]))
    metrics = dict(total=Decimal(total), **{f"dimension:{key}": v for key, v in dimensions.items()})
    norm_result = None
    if ready and context is not None and rules["norms"]:
        norm = next((row for row in rules["norms"] if matches(row["when"], context)), None)
        found = next((row for row in norm["rows"] if contains(row, Decimal(total))), None) if norm else None
        norm_result = dict(status="Matched" if found else "OutOfRange" if norm else "NoCohort")
        if norm:
            norm_result.update({key: norm[key] for key in ("id", "label", "version", "reference")})
        if found:
            norm_result.update(value=found["value"], interval=found)
            metrics["standard"] = Decimal(found["value"])
    grades = {}
    if ready:
        for metric in sorted({row["metric"] for row in rules["bands"]}):
            grade = next((row for row in rules["bands"] if row["metric"] == metric and metric in metrics and contains(row, metrics[metric])), None)
            grades[metric] = grade
    return dict(total=total, exact_total=serial(exact), dimensions=[dict(id=row["id"], label=row["label"], score=serial(dimensions[row["id"]])) for row in rules["dimensions"]],
                answered=len(weights), active=sum(row["state"] != "Skipped" for row in trace), missing_required=blocking,
                ready=ready, provisional=not complete, applicability=group, direction=rules["direction"], norm=norm_result, grades=grades, trace=trace)
