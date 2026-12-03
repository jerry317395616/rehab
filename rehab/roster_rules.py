"""Weekly roster validation and deterministic date expansion."""

import re
from datetime import date, datetime, time, timedelta

from rehab.admin_policy import identifier
from rehab.assessment_rules import validate_note

KINDS = {
    "Work": "上班", "Duty": "值班", "Leave": "请假", "Rest": "调休", "Travel": "出差",
}
AVAILABLE = {"Work", "Duty"}
HOURS = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


def day(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value)
    except (TypeError, ValueError):
        pass
    raise ValueError("请选择有效日期。")


def period(start, end):
    start, end = day(start), day(end)
    if start > end:
        raise ValueError("结束日期须晚于或等于开始日期。")
    return start, end


def normalize_slots(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 56:
        raise ValueError("请设置 1 至 56 个每周班次时段。")
    slots = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("班次格式无效。")
        weekday, start, end, kind = (row.get(key) for key in ("weekday", "start", "end", "kind"))
        if type(weekday) is not int or not 0 <= weekday < 7 or not isinstance(kind, str) or kind not in KINDS:
            raise ValueError("请选择有效的星期和工作类型。")
        if not all(isinstance(value, str) and HOURS.fullmatch(value) for value in (start, end)):
            raise ValueError("班次时间须填写至分钟。")
        if not 0 < (datetime.combine(date.min, time.fromisoformat(end))
                    - datetime.combine(date.min, time.fromisoformat(start))).total_seconds() <= 12 * 3600:
            raise ValueError("单个班次须在同一天内，时长须大于 0 且不超过 12 小时。")
        projects = row.get("projects") or []
        if not isinstance(projects, list) or len(projects) > 20 or (kind in AVAILABLE) != bool(projects):
            raise ValueError("上班、值班须选择 1 至 20 个治疗项目，请假、调休、出差不设置项目。")
        projects = [identifier(project, "治疗项目") for project in projects]
        if len(projects) != len(set(projects)):
            raise ValueError("同一时段的治疗项目不能重复。")
        slots.append(dict(weekday=weekday, start=start, end=end, kind=kind, projects=sorted(projects)))
    slots.sort(key=lambda row: (row["weekday"], row["start"]))
    for previous, current in zip(slots, slots[1:]):
        if previous["weekday"] == current["weekday"] and previous["end"] > current["start"]:
            weekday = "一二三四五六日"[current["weekday"]]
            raise ValueError(
                f"周{weekday} {previous['start']}–{previous['end']} 与 "
                f"{current['start']}–{current['end']} 重叠，请调整其中一个班次。"
            )
    return slots


def normalize_people(rows, needs_evidence):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise ValueError("请选择 1 至 100 名适用治疗师。")
    people = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("适用人员格式无效。")
        therapist = identifier(row.get("therapist"), "治疗师")
        if therapist in people:
            raise ValueError("同一治疗师不能重复选择。")
        people[therapist] = validate_note(row.get("evidence") or "", "资质核验依据",
                                          required=needs_evidence, maximum=140)
    return [dict(therapist=therapist, evidence=evidence) for therapist, evidence in sorted(people.items())]


def expand(slots, start, end):
    for offset in range((end - start).days + 1):
        current = start + timedelta(days=offset)
        for slot in slots:
            if slot["weekday"] == current.weekday():
                yield current, datetime.combine(current, time.fromisoformat(slot["start"])), \
                    datetime.combine(current, time.fromisoformat(slot["end"])), slot
