"""Room profiles, appointment rules and concurrent resource accounting."""

import json
import re
from datetime import timedelta

import frappe
from frappe.utils import now_datetime
from rehab.service_unit_rules import fits

PROFILE = "Rehab Room Profile"
KINDS = (
    "综合治疗",
    "运动治疗",
    "作业治疗",
    "言语治疗",
    "物理因子治疗",
    "认知训练",
    "儿童康复",
    "团体治疗",
    "其他",
)
FIELDS = {"kind", "building", "floor", "room_no", "capacity", "bookable", "hours", "projects"}


def installed():
    return bool(frappe.db.sql("select 1 from `tabDocType` where name=%s", (PROFILE,)))


def install():
    if installed():
        for name in frappe.get_all(
            "Rehab Resource",
            filters={"resource_type": "Room"},
            pluck="name",
            order_by="creation,name",
        ):
            ensure(name)


def ensure(name):
    from frappe.model.naming import make_autoname

    code = frappe.db.get_value(PROFILE, {"room": name}, "name", for_update=True)
    if not code:
        code = make_autoname("CD-.#####")
        frappe.get_doc(dict(doctype=PROFILE, name=code, room=name, profile_json="{}")).db_insert()
    return code


def profiles(names, lock=False):
    if not names or not installed():
        return {}
    rows = frappe.db.get_values(
        PROFILE,
        {"room": ["in", list(names)]},
        ["name", "room", "profile_json"],
        as_dict=True,
        for_update=lock,
    )
    return {row.room: dict(code=row.name, **json.loads(row.profile_json)) for row in rows}


def policy(name, lock=False):
    return profiles([name], lock).get(name, {})


def validate(values, company, department):
    from rehab import charge_access as A

    from rehab.roster_board import catalog

    data = A.payload(values, FIELDS)
    result = {
        field: A.text(data.get(field) or "", 60, empty=True)
        for field in ("kind", "building", "floor", "room_no")
    }
    if result["kind"] and result["kind"] not in KINDS:
        A.fail("请选择有效的场地类型。")
    seats = data.get("capacity", 1)
    if type(seats) is not int or not 1 <= seats <= 10000:
        A.fail("场地容量须为 1 至 10000 的整数。")
    result.update(capacity=seats, bookable=A.switch(data.get("bookable", True)))
    projects = data.get("projects", [])
    if not isinstance(projects, list) or len(projects) > 500:
        A.fail("场地适用项目无效。")
    result["projects"] = list(dict.fromkeys(A.text(item) for item in projects))
    if projects and not set(result["projects"]).issubset(catalog(company, department)):
        A.fail("适用项目必须为本机构及科室可用的治疗项目。")
    hours = data.get("hours", [])
    if not isinstance(hours, list) or len(hours) > 14:
        A.fail("请设置最多 14 个开放时段。")
    result["hours"] = []
    for rule in hours:
        rule = A.payload(rule, {"days", "start", "end"})
        days = rule.get("days")
        start, end = rule.get("start"), rule.get("end")
        if (
            not isinstance(days, list)
            or not days
            or any(type(d) is not int or d not in range(1, 8) for d in days)
            or not all(
                isinstance(t, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t)
                for t in (start, end)
            )
            or start >= end
        ):
            A.fail("请为每个时段选择开放星期，结束时间须晚于开始时间。")
        if any(
            set(days) & set(r["days"]) and start < r["end"] and end > r["start"]
            for r in result["hours"]
        ):
            A.fail("同一天的场地开放时段不能重叠。")
        result["hours"].append(dict(days=sorted(set(days)), start=start, end=end))
    return result


def save(doc, values):
    from rehab import charge_access as A

    if not installed():
        A.fail("场地资料尚未初始化，请联系管理员。")
    data = validate(values, doc.company, doc.department)
    if doc.get("native_service_unit"):
        from rehab.service_unit_capacity import unit

        _, capacity = unit(doc.native_service_unit, doc.company, True)
        if data["capacity"] > capacity:
            A.fail("场地容量不能超过关联医疗服务单元容量。")
    frappe.db.set_value(
        PROFILE, ensure(doc.name), "profile_json", json.dumps(data, ensure_ascii=False)
    )


def open_during(config, start, end):
    if not config.get("hours"):
        return True
    return start.date() == end.date() and any(
        start.isoweekday() in rule["days"]
        and rule["start"] <= start.strftime("%H:%M")
        and end.strftime("%H:%M:%S.%f") <= rule["end"] + ":00.000000"
        for rule in config["hours"]
    )


def permitted(config, project):
    return config.get("bookable", 1) and (
        not config.get("projects") or project in config["projects"]
    )


def check(config, project, start, end):
    from rehab import charge_access as A

    if not config.get("bookable", 1):
        A.fail("该治疗场地已暂停预约，请更换场地。")
    if not permitted(config, project):
        A.fail("该治疗场地未开放本治疗项目，请更换场地或核对适用项目。")
    if not open_during(config, start, end):
        A.fail("场地开放时间未覆盖完整治疗及准备时段。")


def check_seats(room, config, proposals, lock, exclude=None, live=False):
    from rehab import charge_access as A

    from rehab.execution_history import occupancy

    if "capacity" not in config:
        return
    left = min(a for a, b in proposals)
    right = max(b for a, b in proposals)
    events = occupancy([], [], [room], left, right, lock, exclude, resource_projection=True)
    if live:
        running = frappe.db.sql(
            """select distinct r.treatment_task from `tabRehab Treatment Execution` r
           join `tabRehab Treatment Task` t on t.name=r.treatment_task
           where r.status='Running' and t.room=%s and t.name!=%s for update nowait""",
            (room, exclude),
        )
        known = {row.task_key for row in events}
        extra = [(left, right) for (name,) in running if name not in known]
    else:
        extra = []
    if not fits([(e.starts_at, e.ends_at) for e in events] + extra, proposals, config["capacity"]):
        A.fail("所选时段场地容量不足，包含治疗结束后的准备时间，请调整安排。")


def live_capacity(task):
    data = policy(task.room, True)
    if data.get("capacity", 1) <= 1:
        return False
    start = now_datetime()
    check_seats(
        task.room, data, [(start, start + timedelta(microseconds=1))], True, task.name, True
    )
    return True


def device_choices(rows):
    """Return only identifiers already included in this order's authorized choices."""
    rooms = [r.name for r in rows if r.resource_type == "Room"]
    devices = [r.name for r in rows if r.resource_type == "Equipment"]
    if not rooms or not devices:
        return {}
    details = {
        r.name: r
        for r in frappe.get_all(
            "Rehab Resource",
            filters={"name": ["in", rooms + devices]},
            fields=["name", "area", "portable"],
        )
    }
    return {
        room: [
            d
            for d in devices
            if d in details
            and (
                not details[d].area or details[d].portable or details[d].area == details[room].area
            )
        ]
        for room in rooms
        if room in details
    }
