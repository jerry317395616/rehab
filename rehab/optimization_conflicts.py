"""Conflict evidence about requested objects, independent of Frappe."""

from collections import defaultdict
from bisect import bisect_left, bisect_right

KINDS = {"assigned_to": "Staff", "room": "Room", "equipment": "Equipment", "patient": "Patient"}


def entry(order, kind, object_name, reason, other_order=None):
    return dict(rehab_order=order, kind=kind, object_name=object_name, reason=reason, other_order=other_order)


def distinct(rows):
    return list({tuple(row.values()): row for row in rows}.values())


def overlap(left, right):
    return left["starts_at"] < right["ends_at"] and right["starts_at"] < left["ends_at"]


def competing(left, right):
    if not overlap(left, right):
        return []
    return [
        entry(left["rehab_order"], kind, left[field], "与保留方案在候选时段重叠。", right.get("rehab_order"))
        for field, kind in KINDS.items() if left.get(field) and left[field] == right.get(field)
    ]


def frequency(payload, job, jobs, order):
    days = set()
    for variant in job["variants"]:
        for start, end in variant["starts"]:
            days.update(range(start // 1440, end // 1440 + 1))
    if not days:
        return None
    prescription = payload.get("prescriptions", {}).get(job["order"])
    limits = {day: job["daily_limit"] for day in days}
    if prescription and prescription["period_kind"] == "Calendar" and prescription["period_days"] == 1:
        used = defaultdict(int)
        for row in prescription["history"]:
            used[row["start_us"] // 86400000000] += 1
        limits = {day: min(limit, max(0, prescription["period_limit"] - used[day])) for day, limit in limits.items()}
    gap = job["gap_days"]
    if gap:
        last = -gap - 1
        available = 0
        for day in sorted(days):
            if limits[day] and day - last >= gap:
                available += 1
                last = day
    else:
        available = sum(limits.values())
    if available < len(jobs):
        return entry(order, "Frequency", order,
                     f"候选日期按每日次数和相邻治疗间隔最多安排 {available} 次，本批申请 {len(jobs)} 次。")
    return None


def unit_conflict(payload, candidate, retained):
    unit = candidate.get("unit")
    if not unit or candidate.get("native_appointment"):
        return None
    data = payload["units"][unit]
    events = defaultdict(int)
    start, end = candidate["starts_at"], candidate["ends_at"]
    busy = data["busy"]
    start_index = bisect_right(busy, start, key=lambda item: item[1])
    periods = []
    for index in range(start_index, len(busy)):
        item = busy[index]
        if item[0] >= end:
            break
        periods.append(item)
    others = [item for item in retained if item.get("unit") == unit
              and not item.get("native_appointment") and overlap(candidate, item)]
    periods.extend((item["starts_at"], item["ends_at"], 1) for item in others)
    for left, right, count in periods:
        if left < end and right > start:
            events[max(left, start)] += count
            events[min(right, end)] -= count
    load = 0
    for minute, change in sorted(events.items()):
        load += change
        if load >= data["capacity"] and minute < end:
            return entry(candidate["rehab_order"], "Room", candidate["room"],
                         "候选时段的医疗服务单元已达到可预约容量。")
    return None


def deferred_conflicts(payload, mapping, deferred, retained, frequency_evidence=()):
    rows = []
    units = {variant["id"]: variant.get("unit") for job in payload["jobs"] for variant in job["variants"]}
    picked = [
        {**mapping["variants"][item["variant"]], **mapping["jobs"][item["job"]],
         "assigned_to": mapping["variants"][item["variant"]]["therapist"],
         "starts_at": item["start"], "ends_at": item["end"], "unit": units[item["variant"]]}
        for item in retained
    ]
    groups = defaultdict(list)
    for job in payload["jobs"]:
        groups[job["order"]].append(job)
    for key, state in deferred.items():
        group = groups[key]
        first = group[0]
        source = mapping["jobs"][first["id"]]
        order = source["rehab_order"]
        if state == "Unresolved":
            rows.append(entry(order, "Unresolved", order, "在试算时限内未能判定可行性，请缩小范围后重试。"))
            continue
        if state != "Conflict":
            continue
        proof = frequency(payload, first, group, order)
        if not proof and key in frequency_evidence:
            proof = entry(order, "Frequency", order, "频次约束使本批组合无解，请核对同一医嘱及跨医嘱次数和间隔。")
        if proof:
            rows.append(proof)
        found = {}
        for variant in first["variants"]:
            values = mapping["variants"][variant["id"]]
            start = variant["starts"][0][0]
            candidate = {**source, **values, "assigned_to": values["therapist"],
                         "starts_at": start, "ends_at": start + first["duration"], "unit": variant.get("unit")}
            capacity = unit_conflict(payload, candidate, picked)
            if capacity:
                found.setdefault(("Room", candidate["room"], None), capacity)
            for existing in picked:
                if not any(candidate.get(field) and candidate[field] == existing.get(field) for field in KINDS):
                    continue
                lower = existing["starts_at"] - first["duration"] + 1
                lower = -(-lower // payload["grid"]) * payload["grid"]
                domains = variant["starts"]
                index = bisect_left(domains, lower, key=lambda item: item[1])
                if index == len(domains):
                    continue
                start = max(lower, domains[index][0])
                witness = {**candidate, "starts_at": start, "ends_at": start + first["duration"]}
                for conflict in competing(witness, existing):
                    key = (conflict["kind"], conflict["object_name"], conflict["other_order"])
                    if len(found) < 60:
                        found.setdefault(key, conflict)
        rows.extend(found.values())
        if not proof and not found:
            rows.append(entry(order, "Combination", order, "资源与医嘱约束组合无解，请核对完整申请或扩大试算范围。"))
    return rows
