"""Bounded, site-local fixed slots and recurring treatment plans."""

from datetime import date, datetime, time, timedelta


def frequency_limit(reason):
    return reason.startswith(("治疗次数超过医嘱", "同一患者跨医嘱的项目组合计超过")) and "上限" in reason


def ranked_reasons(reasons, coverage_gaps):
    # Off-duty grid points do not explain a failure inside an eligible shift.
    eligible = [reason for reason in reasons if reason not in coverage_gaps]
    return sorted(eligible or reasons, key=lambda r: (not frequency_limit(r), -reasons[r]))[:3]


def integer(value, low, high, label):
    if isinstance(value, bool):
        raise ValueError(label + "须为整数。")
    try:
        number = int(str(value))
    except ValueError, TypeError:
        raise ValueError(label + "须为整数。") from None
    if not low <= number <= high:
        raise ValueError(label + "超出允许范围。")
    return number


def day(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError, TypeError:
        raise ValueError("请填写有效日期。") from None


def clock(value):
    if isinstance(value, timedelta):
        seconds = value.total_seconds()
        if seconds < 0 or seconds >= 86400 or seconds % 60:
            raise ValueError("时段须为当日整分钟。")
        return time(int(seconds // 3600), int(seconds % 3600 // 60))
    try:
        result = value if isinstance(value, time) else time.fromisoformat(str(value))
    except ValueError, TypeError:
        raise ValueError("请填写有效时间。") from None
    if result.second or result.microsecond or result.tzinfo:
        raise ValueError("时段须为站点时间的整分钟。")
    return result


def slot(row):
    value = {key: row.get(key) for key in ("name", "company", "department", "assigned_to", "room")}
    if not value["company"] or not value["department"]:
        raise ValueError("每个时段须指定机构和科室。")
    value.update(
        enabled=bool(int(row.get("enabled", 1))),
        weekday=integer(row.get("weekday"), 0, 6, "星期"),
        valid_from=day(row.get("valid_from")),
        valid_to=day(row.get("valid_to")),
        starts_at=clock(row.get("starts_at")),
        ends_at=clock(row.get("ends_at")),
    )
    if value["valid_to"] < value["valid_from"] or value["ends_at"] <= value["starts_at"]:
        raise ValueError("生效日期和时段的结束须晚于开始，时段不能跨日。")
    return value


def matches(row, company, department, start, end):
    row = slot(row)
    return bool(
        row["enabled"]
        and row["company"] == company
        and row["department"] == department
        and start.date() == end.date()
        and row["valid_from"] <= start.date() <= row["valid_to"]
        and start.weekday() == row["weekday"]
        and start.time() == row["starts_at"]
        and end.time() == row["ends_at"]
    )


def fixed_starts(rows, company, department, dates, duration):
    """Return exact minute starts, including times between the quarter-hour ticks."""
    days = set(dates)
    starts = set()
    span = timedelta(minutes=duration)
    for row in rows:
        entry = slot(row)
        for date_ in days:
            if entry["weekday"] != date_.weekday():
                continue
            start = datetime.combine(date_, entry["starts_at"])
            if matches(entry, company, department, start, start + span):
                starts.add(start)
    return sorted(starts)


def recurrence(start_date, end_date, weekdays, starts_at, ends_at, count):
    first, last = day(start_date), day(end_date)
    if last < first or (last - first).days > 366:
        raise ValueError("批量日期范围须在一年内。")
    if not isinstance(weekdays, list) or not weekdays or len(weekdays) > 7:
        raise ValueError("请选择重复星期。")
    days = {integer(value, 0, 6, "星期") for value in weekdays}
    left, right = clock(starts_at), clock(ends_at)
    if right <= left:
        raise ValueError("结束时间须晚于开始，不能跨日。")
    count = integer(count, 1, 50, "预约次数")
    result = []
    for offset in range((last - first).days + 1):
        value = first + timedelta(days=offset)
        if value.weekday() in days:
            result.append(
                dict(
                    starts_at=datetime.combine(value, left), ends_at=datetime.combine(value, right)
                )
            )
            if len(result) == count:
                return result
    raise ValueError("日期范围内的符合时段不足，请调整日期或次数。")


def assert_distinct(plans, room_buffer=0, equipment_buffer=0):
    """A single patient's recurring visits cannot overlap, including resource cleanup."""
    ordered = sorted(plans, key=lambda row: row["starts_at"])
    buffer = timedelta(minutes=max(room_buffer, equipment_buffer))
    if any(a["ends_at"] + buffer > b["starts_at"] for a, b in zip(ordered, ordered[1:])):
        raise ValueError("批量时段之间存在治疗或资源准备时间冲突。")


def assert_changes(plans):
    for index, left in enumerate(plans):
        for right in plans[index + 1 :]:
            start = max(left["starts_at"], right["starts_at"])
            if left["patient"] == right["patient"] or set(left["people"]) & set(right["people"]):
                if start < min(left["ends_at"], right["ends_at"]):
                    raise ValueError("拟调整的预约之间存在患者或人员冲突。")
            for resource, buffer in (("rooms", "room_buffer"), ("devices", "equipment_buffer")):
                if set(left[resource]) & set(right[resource]) and start < min(
                    left["ends_at"] + timedelta(minutes=left[buffer]),
                    right["ends_at"] + timedelta(minutes=right[buffer]),
                ):
                    raise ValueError("拟调整的预约之间存在资源或准备时间冲突。")


def same_group(left, right):
    return bool(
        left.get("rehab_group_session")
        and left.get("rehab_group_session") == right.get("rehab_group_session")
        and all(
            str(left.get(key) or "") == str(right.get(key) or "")
            for key in (
                "company",
                "department",
                "therapy_type",
                "assigned_to",
                "starts_at",
                "ends_at",
                "room",
                "therapy_team",
            )
        )
    )
