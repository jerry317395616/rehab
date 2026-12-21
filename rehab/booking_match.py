"""Bounded, deterministic shortlists. These functions never authorize an appointment."""

from collections import defaultdict
from itertools import combinations, islice, product, zip_longest

from rehab.assignment_rules import date_time, selected


def equipment_sets(rules, available, categories, required, limit=12):
    """Use the same Any / All and per-type quantities as treatment execution."""
    if not required:
        return [()]
    devices = sorted(set(available))
    types = rules["equipment_types"]
    if not types:
        return list(islice(combinations(devices, rules["equipment_count"]), limit))
    groups = []
    for row in types:
        eligible = [d for d in devices if categories.get(d) == row["type"]]
        groups.append(list(islice(combinations(eligible, row["quantity"]), limit)))
    if rules["equipment_mode"] == "All":
        return [
            tuple(sorted(device for group in bundle for device in group))
            for bundle in islice(product(*groups), limit)
        ]
    return list(islice(interleave(groups), limit))


def interleave(groups):
    for row in zip_longest(*groups):
        yield from (value for value in row if value is not None)


def resources(plan, categories, room="", devices=(), limit=12):
    rooms = sorted(
        r["name"]
        for r in plan["resources"]
        if r["resource_type"] == "Room" and (not room or room == r["name"])
    )
    available = {r["name"] for r in plan["resources"] if r["resource_type"] == "Equipment"}
    rules = plan["rules"]
    required = (
        rules["requires_equipment"]
        or (plan.get("prescription") or {}).get("equipment") == "Required"
    )
    choices = []
    for name in rooms:
        pool = available.intersection(plan.get("device_rooms", {}).get(name, available))
        if devices:
            sets = [tuple(devices)] if pool.issuperset(devices) else []
        else:
            sets = equipment_sets(rules, pool, categories, required, limit)
        if sets:
            choices.append([(name, group) for group in sets])
        if len(choices) >= limit:
            break
    return list(islice(interleave(choices), limit))


def indexed_shifts(shifts):
    result = defaultdict(list)
    for row in shifts:
        result[row["therapist"]].append((date_time(row["starts_at"]), date_time(row["ends_at"])))
    return result


def participants(history, shifts, start, end, count, allowed, pinned, therapist):
    route = selected(history, start)
    if not route or (therapist and route["assigned_to"] != therapist):
        return None, [], "该时段没有匹配的生效分派。"
    primary = route["assigned_to"]

    def covers(user):
        return any(a <= start and end <= b for a, b in shifts.get(user, ()))

    if count and not covers(primary):
        return None, [], "责任治疗师缺少覆盖本项目完整时段的核验班次。"
    needed = max(count - 1, 0)
    people = sorted(u for u in allowed if u != primary and covers(u)) if needed else []
    if pinned:
        groups = [tuple(pinned)] if len(pinned) == needed and set(people).issuperset(pinned) else []
    else:
        groups = list(islice(combinations(people, needed), 12))
    if not groups:
        return None, [], "缺少可全程参与且班次匹配的协作治疗师。"
    return route, groups, None


def proposals(rooms, teams, offset, limit):
    """Try several resource combinations without starving later time slots."""
    size = len(rooms) * len(teams)
    for i in range(offset, offset + min(size, limit)):
        index = i % size
        room, devices = rooms[index % len(rooms)]
        team = teams[(index % len(rooms) + index // len(rooms)) % len(teams)]
        yield room, list(devices), list(team)
