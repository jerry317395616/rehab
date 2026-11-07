"""Normalize saved scheduling policy and narrow the operational request."""

from datetime import date

from rehab.optimization_rules import bounded, decode, policy, selected

POLICY_FIELDS = (
    "daily_start", "daily_end", "weekdays", "grid", "mode", "time_weight", "load_weight", "seconds",
)
POOLS = {"staff": "治疗师", "rooms": "治疗场地", "equipment": "设备"}


def normalize(value):
    value = decode(value, dict)
    if set(value) - {*POLICY_FIELDS, *POOLS, "min_duration", "max_duration", "assignment_mode"}:
        raise ValueError("排程配置包含未知字段。")
    anchor = date(2000, 1, 1)
    timing = policy({**{key: value[key] for key in POLICY_FIELDS if key in value},
                     "starts_on": str(anchor), "ends_on": str(anchor)}, anchor)
    result = {key: timing[key] for key in POLICY_FIELDS}
    result.update({key: selected(value.get(key), label) for key, label in POOLS.items()})
    result["min_duration"] = bounded(value.get("min_duration", 5), "最短治疗时长", 5, 720)
    result["max_duration"] = bounded(value.get("max_duration", 720), "最长治疗时长", result["min_duration"], 720)
    mode = value.get("assignment_mode", "Individual")
    if mode not in ("Individual", "Team"):
        raise ValueError("请选择个人或团队派工方式。")
    result["assignment_mode"] = mode
    return result


def narrow(requests, timing, config):
    result = []
    for request in requests:
        row = dict(request)
        if not config["min_duration"] <= row["duration"] <= config["max_duration"]:
            raise ValueError("请求时长不在所选排程规则的允许范围内。")
        if config["staff"] and row["therapist"] and row["therapist"] not in config["staff"]:
            raise ValueError("指定治疗师超出所选排程规则的人员范围。")
        if row["team"] and config["assignment_mode"] == "Individual":
            raise ValueError("已指定治疗组，请选择团队派工规则或清除指定治疗组。")
        row["assignment_mode"] = config["assignment_mode"]
        for key in ("rooms", "equipment"):
            if not config[key] or not row[key] or (key == "equipment" and not row["need_equipment"]):
                continue
            pool = set(row[key]).intersection(config[key])
            if not pool:
                raise ValueError(f"所选{POOLS[key]}超出排程规则的资源范围。")
            row[key] = sorted(pool)
        result.append(row)
    return result, {**timing, **{key: config[key] for key in POLICY_FIELDS}}


def assert_assignment(row, config):
    for field, pool in (("assigned_to", "staff"), ("room", "rooms"), ("equipment", "equipment")):
        if row.get(field) and config[pool] and row[field] not in config[pool]:
            raise ValueError(f"调整超出该方案原始规则的{POOLS[pool]}范围。")
    if bool(row.get("therapy_team")) != (config["assignment_mode"] == "Team"):
        raise ValueError("调整须沿用该方案原始规则的派工方式。")
