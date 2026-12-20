"""Stable links between the clinical plan, individual goals and prescribed rows."""

import re
from datetime import date

from rehab.plan_schedule import check_order


def line_goals(goals, items):
    if not any("goal_ids" in line for line in items):
        return  # Older published plans only carried plan-level goals.
    if (
        not isinstance(goals, list)
        or not all(isinstance(g, str) and g for g in goals)
        or len(set(goals)) != len(goals)
    ):
        raise ValueError("请选择本疗程的康复目标，且不能重复。")
    covered = set()
    for i, line in enumerate(items, 1):
        ids = line.get("goal_ids")
        if (
            not isinstance(ids, list)
            or not ids
            or not all(isinstance(g, str) and g in goals for g in ids)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError(f"第 {i} 项须关联本方案已选的康复目标，且不能重复。")
        covered.update(ids)
    if covered != set(goals):
        raise ValueError("还有康复目标未关联治疗项目，请检查各项目的目标。")


def order_line(content, ref, item, complete):
    if (
        not isinstance(ref, dict)
        or set(ref) != {"plan", "episode", "modified", "line"}
        or not all(
            isinstance(ref[k], str) and ref[k].strip() for k in ("plan", "episode", "modified")
        )
    ):
        raise ValueError("治疗方案来源不完整，请重新选择。")
    number = ref["line"]
    if type(number) is not int or not 1 <= number <= len(content["items"]):
        raise ValueError("治疗方案项目序号无效。")
    line = content["items"][number - 1]
    if line.get("therapy_type") != item.get("therapy_type") or line.get("reuse_order"):
        raise ValueError("项目与原方案不符或已指定复用医嘱。")
    if complete:
        if type(item.get("sessions")) is not int or item["sessions"] != line["sessions"]:
            raise ValueError("本次计划次数与方案不一致，请先调整方案。")
        try:
            start, end, first, last = [
                date.fromisoformat(x)
                for x in (item["start_date"], item["end_date"], line["starts_on"], line["ends_on"])
            ]
        except TypeError, KeyError, ValueError:
            raise ValueError("请核对方案与本次医嘱的日期。") from None
        if not first <= start <= end <= last:
            raise ValueError("医嘱日期须在本项治疗计划的有效期内。")
        if line.get("responsible_role") != item.get("execution_role"):
            raise ValueError("执行岗位已变化，请先核对治疗项目及方案。")
        check_order(line, item, (end - start).days + 1)
        if re.fullmatch(r"(每天|每日)(最多)?(1|一)次", "".join(line.get("frequency", "").split())):
            rx = item.get("prescription") or {}
            if (rx.get("period_kind"), rx.get("period_days"), rx.get("period_limit")) != (
                "Calendar",
                1,
                1,
            ):
                raise ValueError("本项方案要求每天一次，请核对医嘱频次或先调整方案。")
    return line
