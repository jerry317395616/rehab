"""Generate only the four scheduling DocTypes owned by Rehab."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "rehab/rehab/doctype"
ROLES = ("Rehab Manager", "Rehab Physician", "Rehab Therapist", "Rehab Nurse", "Rehab Clinical Reviewer", "Rehab Auditor")


def field(name, label, kind="Data", options=None, **extra):
    return {"fieldname": name, "label": label, "fieldtype": kind,
            **({"options": options} if options else {}), **extra}


def write(name, fields, *, master=False, **extra):
    slug = name.lower().replace(" ", "_")
    path = ROOT / slug
    path.mkdir(exist_ok=True)
    (path / "__init__.py").touch()
    permissions = [{"role": role, "read": 1, "select": 1,
                    **({"create": 1, "write": 1} if master and role == "Rehab Manager" else {})}
                   for role in ROLES]
    for row in fields:
        if row["fieldname"] in ("patient", "rehab_order", "assigned_to", "therapist", "starts_at", "status", "room", "equipment", "treatment_task"):
            row["search_index"] = 1
    value = {"doctype": "DocType", "name": name, "module": "Rehab", "custom": 0,
        "engine": "InnoDB", "track_changes": 1, "allow_rename": 0,
        "autoname": "hash", "sort_field": "modified", "sort_order": "DESC",
        "field_order": [row["fieldname"] for row in fields], "fields": fields,
        "permissions": permissions, **extra}
    (path / (slug + ".json")).write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


write("Rehab Resource", [
    field("resource_name", "资源名称", reqd=1, in_list_view=1),
    field("display_label", "大屏资源代号"),
    field("resource_type", "资源类型", "Select", "Room\nEquipment", reqd=1, in_list_view=1),
    field("company", "所属机构", "Link", "Company", reqd=1),
    field("department", "所属科室", "Link", "Medical Department", reqd=1),
    field("area", "排程归属区域", "Link", "Rehab Treatment Area"),
    field("portable", "允许跨区域使用的移动设备", "Check", default="0"),
    field("enabled", "启用", "Check", default="1"),
    field("asset", "关联原生资产", "Link", "Asset", read_only=1, hidden=1, permlevel=1, unique=1),
    field("notes", "资源说明", "Small Text"),
], master=True, title_field="resource_name", search_fields="resource_name,resource_type")

write("Rehab Staff Shift", [
    field("therapist", "治疗师账号", "Link", "User", reqd=1, in_list_view=1),
    field("company", "所属机构", "Link", "Company", reqd=1),
    field("department", "所属科室", "Link", "Medical Department", reqd=1),
    field("therapy_type", "已核验适用项目", "Link", "Therapy Type", reqd=1, in_list_view=1),
    field("starts_at", "班次开始", "Datetime", reqd=1, in_list_view=1),
    field("ends_at", "班次结束", "Datetime", reqd=1),
    field("credential_reference", "资质核验依据", reqd=1),
    field("verified_by", "核验人", "Link", "User", read_only=1),
    field("enabled", "启用", "Check", default="1"),
], master=True)

fields = [
    field("rehab_order", "康复医嘱", "Link", "Rehab Order", reqd=1, in_list_view=1),
    field("patient", "患者", "Link", "Patient", reqd=1),
    field("patient_name", "患者姓名", in_list_view=1),
    field("company", "所属机构", "Link", "Company", reqd=1),
    field("department", "科室", "Link", "Medical Department", reqd=1),
    field("therapy_type", "治疗项目", "Link", "Therapy Type", reqd=1, in_list_view=1),
    field("assigned_to", "指定治疗师", "Link", "User", reqd=1, in_list_view=1),
    field("scheduled_by", "排程人", "Link", "User", reqd=1),
    field("starts_at", "治疗开始", "Datetime", reqd=1, in_list_view=1),
    field("ends_at", "治疗结束", "Datetime", reqd=1),
    field("room", "治疗场地", "Link", "Rehab Resource", reqd=1),
    field("equipment", "治疗设备", "Link", "Rehab Resource"),
    field("equipment_asset", "排程时关联资产", "Link", "Asset", hidden=1, permlevel=1),
    field("area", "排程归属区域", "Link", "Rehab Treatment Area", search_index=1),
    field("area_label", "排程时区域名称"),
    field("therapy_team", "治疗组", "Link", "Rehab Therapy Team", search_index=1),
    field("team_label", "排程时治疗组名称"),
    field("team_member_alias", "排程时组内人员代号"),
    field("status", "任务状态", "Select", "Scheduled\nAccepted\nCompleted\nNot Completed\nCancelled", default="Scheduled", in_list_view=1),
    field("clinical_notes_snapshot", "医嘱注意事项快照", "Small Text"),
    field("risk_acknowledged_by", "排程风险核对人", "Link", "User"),
    field("risk_acknowledged_at", "风险核对时间", "Datetime"),
    field("notes", "排程备注", "Small Text"),
    field("accepted_by", "接单人", "Link", "User"),
    field("accepted_at", "接单时间", "Datetime"),
    field("therapy_session", "已提交治疗记录", "Link", "Therapy Session", unique=1),
    field("closed_by", "关闭人", "Link", "User"),
    field("closed_at", "关闭时间", "Datetime"),
    field("close_reason", "未完成或取消原因", "Small Text"),
    field("request_key", "排程请求键", unique=1, hidden=1),
    field("request_payload_digest", "原始请求摘要", hidden=1),
]
for row in fields:
    row["read_only"] = 1
write("Rehab Treatment Task", fields, title_field="patient_name", search_fields="patient_name,rehab_order,therapy_type")

fields = [
    field("treatment_task", "治疗任务", "Link", "Rehab Treatment Task", reqd=1),
    field("action", "操作", reqd=1, in_list_view=1),
    field("actor", "操作人", "Link", "User", reqd=1),
    field("event_time", "操作时间", "Datetime", reqd=1, in_list_view=1),
    field("from_status", "原状态"), field("to_status", "新状态"),
    field("reason", "原因", "Small Text"),
    field("before_snapshot", "操作前排程", "Code", "JSON"),
    field("after_snapshot", "操作后排程", "Code", "JSON"),
]
for row in fields:
    row["read_only"] = 1
write("Rehab Treatment Event", fields)
