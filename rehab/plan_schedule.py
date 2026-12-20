"""Relative schedules are reusable. Absolute dates and clinical notes stay on the plan."""

from datetime import date

FIELDS = {"period_kind", "period_days", "period_limit", "planned_duration"}


def integer(value, maximum):
    return type(value) is int and 1 <= value <= maximum


def check(schedule, sessions, days, limits=None):
    if (
        not isinstance(schedule, dict)
        or set(schedule) != FIELDS
        or schedule["period_kind"] not in ("Calendar", "Rolling")
        or not integer(schedule["period_days"], 366)
        or not integer(schedule["period_limit"], 10000)
        or not integer(schedule["planned_duration"], 720)
        or not integer(sessions, 10000)
    ):
        raise ValueError("请完整填写周期类型、天数、次数上限、计划次数和单次分钟数。")
    period = schedule["period_days"]
    if sessions > ((days + period - 1) // period) * schedule["period_limit"]:
        raise ValueError("当前项目周期内无法完成计划次数，请调整频次、日期或次数。")
    if (
        limits is not None
        and not limits["duration_min"] <= schedule["planned_duration"] <= limits["duration_max"]
    ):
        raise ValueError("单次时长超出项目允许范围，请按当前项目设置调整。")
    kind = "固定" if schedule["period_kind"] == "Calendar" else "滚动"
    return f"{kind}每 {period} 天最多 {schedule['period_limit']} 次"


def check_line(item, limits=None):
    try:
        start, end = (date.fromisoformat(item.get(k)) for k in ("starts_on", "ends_on"))
        review = date.fromisoformat(item["review_on"]) if item.get("review_on") else None
    except TypeError, ValueError:
        raise ValueError("请核对治疗项目起止日期和复评日期。") from None
    if start > end or (review and not start <= review <= end):
        raise ValueError("项目复评日须在本项治疗起止日期内。")
    return check(item["schedule"], item.get("sessions"), (end - start).days + 1, limits)


def check_order(line, item, days):
    if "schedule" not in line:
        return
    schedule = line["schedule"]
    check(schedule, item["sessions"], days)
    rx = item.get("prescription") or {}
    if any(rx.get(k) != schedule[k] for k in FIELDS):
        raise ValueError("医嘱的周期、频次或单次时长与方案不一致。请核对或先调整方案。")


def template(value, catalog):
    if not isinstance(value, dict) or set(value) != {"span", "review_day", "items"}:
        raise ValueError("模板仅接受相对日期及项目安排。")
    span, items = value["span"], value["items"]
    if not integer(span, 3660) or not integer(value["review_day"], span):
        raise ValueError("请核对方案周期及复评日在周期内的位置。")
    if not isinstance(items, list) or not 1 <= len(items) <= 50:
        raise ValueError("每份模板可安排 1 至 50 项治疗。")
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict) or set(item) != {
            "therapy_type",
            "sessions",
            "schedule",
            "first",
            "last",
            "review_day",
        }:
            raise ValueError("模板项目不能包含患者、目标、医嘱或其他临床信息。")
        first, last, review = item["first"], item["last"], item["review_day"]
        if (
            not integer(last, span)
            or not integer(first, last)
            or (review is not None and (not integer(review, last) or review < first))
        ):
            raise ValueError(f"第 {n} 项的日期或复评节点超出范围。")
        name = item["therapy_type"]
        entry = catalog.get(name) if isinstance(name, str) else None
        if not entry or not entry.get("duration_defaults"):
            raise ValueError(f"第 {n} 项不可用，请核对项目、场景和时长配置。")
        check(item["schedule"], item["sessions"], last - first + 1, entry["duration_defaults"])
    return value
