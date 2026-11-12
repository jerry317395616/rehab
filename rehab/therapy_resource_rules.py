"""Single-patient resource requirements; no group or shared staff bookings."""

import json

SCHEMA = "rehab-therapy-resources-v1"
FIELDS = (
    "rehab_therapist_count",
    "rehab_booking_required",
    "rehab_equipment_count",
    "rehab_equipment_mode",
    "rehab_room_buffer",
    "rehab_equipment_buffer",
)


def whole(value, low, high, label):
    try:
        number = int(value)
        if isinstance(value, bool) or str(number) != str(value).strip():
            raise ValueError
    except ValueError, TypeError:
        raise ValueError(label + "须为整数。") from None
    if not low <= number <= high:
        raise ValueError(f"{label}须在 {low} 至 {high} 之间。")
    return number


def requirements(doc):
    staff = bool(int(doc.get("rehab_requires_therapist") or 0))
    equipment = bool(int(doc.get("rehab_requires_equipment") or 0))
    mode = doc.get("rehab_equipment_mode") or "Any"
    if mode not in ("Any", "All"):
        raise ValueError("请选择有效的设备组合方式。")
    types = []
    for row in doc.get("rehab_equipment_types") or []:
        types.append(
            dict(
                type=row.get("equipment_type"),
                quantity=whole(
                    row.get("quantity") if row.get("quantity") is not None else 1, 1, 10, "设备数量"
                ),
            )
        )
    if mode == "All" and equipment and not types:
        raise ValueError("需要全部类型设备时，请配置设备类型和数量。")
    if mode == "All" and sum(r["quantity"] for r in types) > 10:
        raise ValueError("单次治疗最多配置 10 台设备。")
    return dict(
        schema=SCHEMA,
        requires_therapist=staff,
        therapist_count=whole(
            doc.get("rehab_therapist_count") if doc.get("rehab_therapist_count") is not None else 1,
            1,
            50,
            "治疗师人数",
        )
        if staff
        else 0,
        requires_equipment=equipment,
        equipment_count=whole(
            doc.get("rehab_equipment_count") if doc.get("rehab_equipment_count") is not None else 1,
            1,
            10,
            "设备数量",
        ),
        equipment_mode=mode,
        equipment_types=types,
        booking_required=bool(
            int(
                doc.get("rehab_booking_required")
                if doc.get("rehab_booking_required") is not None
                else 1
            )
        ),
        room_buffer=whole(doc.get("rehab_room_buffer") or 0, 0, 240, "场地准备时间"),
        equipment_buffer=whole(doc.get("rehab_equipment_buffer") or 0, 0, 240, "设备准备时间"),
    )


def identifiers(value, label):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError(label + "格式无效。") from None
    if value is None:
        return []
    if (
        not isinstance(value, list)
        or len(value) > 50
        or any(not isinstance(v, str) or not v.strip() or len(v) > 140 for v in value)
    ):
        raise ValueError(label + "格式无效。")
    if len(value) != len(set(value)):
        raise ValueError(label + "不能重复。")
    return sorted(value)


def selection(rules, primary, collaborators, devices, device_types, mode):
    if mode not in ("Advance", "Onsite"):
        raise ValueError("请选择提前预约或现场安排。")
    if rules["booking_required"] and mode != "Advance":
        raise ValueError("此项目须提前预约，不能直接现场安排。")
    if primary in collaborators:
        raise ValueError("主治疗师不能同时作为协作治疗师。")
    count = 1 + len(collaborators) if rules["requires_therapist"] else 0
    if count != rules["therapist_count"] or (not rules["requires_therapist"] and collaborators):
        raise ValueError(f"此项目需要 {rules['therapist_count']} 名全程参与治疗师，请调整人员。")
    if not rules["requires_equipment"]:
        if not devices:
            return
    types = rules["equipment_types"]
    actual = {}
    for name in devices:
        key = device_types.get(name)
        actual[key] = actual.get(key, 0) + 1
    if not types:
        valid = len(devices) == rules["equipment_count"]
    elif rules["equipment_mode"] == "All":
        valid = actual == {row["type"]: row["quantity"] for row in types}
    else:
        valid = len(actual) == 1 and any(actual == {row["type"]: row["quantity"]} for row in types)
    if not valid:
        raise ValueError("所选设备类型或数量不满足治疗项目要求。")


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
