"""Generate the small phase-one DocType schemas deterministically."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "rehab/rehab/doctype"
ROLES = ["Rehab Manager", "Rehab Physician", "Rehab Clinical Reviewer", "Rehab Therapist", "Rehab Auditor", "Rehab Nurse"]


def f(name, label, kind="Data", **kw):
    return dict(fieldname=name, label=label, fieldtype=kind, **kw)


def save(name, fields, permissions, **kwargs):
    slug = name.lower().replace(" ", "_")
    data = dict(doctype="DocType", name=name, module="Rehab", custom=0,
                engine="InnoDB", track_changes=1, allow_rename=0,
                field_order=[x["fieldname"] for x in fields], fields=fields,
                permissions=permissions, sort_field="modified", sort_order="DESC", **kwargs)
    path = ROOT / slug / (slug + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


fields = [
    f("patient", "患者", "Link", options="Patient", reqd=1, in_list_view=1, search_index=1),
    f("patient_name", "患者姓名", fetch_from="patient.patient_name", read_only=1, in_list_view=1),
    f("company", "所属机构", "Link", options="Company", reqd=1, in_standard_filter=1, search_index=1),
    f("care_setting", "就诊场景", "Select", options="Outpatient\nInpatient\nBedside", default="Outpatient", reqd=1),
    f("clinical_department", "收治临床科室", "Link", options="Medical Department", reqd=1, in_standard_filter=1),
    f("clinical_reviewer", "指定临床签收医生", "Link", options="User", reqd=1, in_standard_filter=1),
    f("assigned_therapist", "指定治疗师", "Link", options="User"),
    f("treatment_section", "治疗内容", "Section Break"),
    f("order_term", "医嘱期限", "Select", options="\nLong Term\nTemporary", in_standard_filter=1,
      description="由开立人明确选择长期或临时。未分类及历史签署医嘱不会自动归为长期。"),
    f("inpatient_record", "关联住院记录", "Link", options="Inpatient Record",
      depends_on="eval:doc.care_setting != 'Outpatient'", description="关联后随医嘱内容一起冻结；须与患者、机构一致。"),
    f("therapy_type", "治疗项目", "Link", options="Therapy Type", reqd=1, in_list_view=1),
    f("sessions_planned", "计划治疗次数", "Int", reqd=1, default="1"),
    f("start_date", "开始日期", "Date", reqd=1, default="Today", search_index=1),
    f("end_date", "结束日期", "Date"),
    f("frequency", "频次说明", reqd=1),
    f("clinical_notes", "医嘱内容与注意事项", "Small Text", reqd=1),
    f("workflow_section", "临床签收与签章", "Section Break"),
    f("status", "医嘱状态", "Select", options="Draft\nPending Review\nAwaiting Signature\nAuthorized\nRejected\nCancelled", default="Draft", read_only=1, no_copy=1, in_list_view=1, in_standard_filter=1),
    f("requested_by", "开立人", "Link", options="User", read_only=1, no_copy=1),
    f("submitted_at", "提交时间", "Datetime", read_only=1, no_copy=1),
    f("reviewed_by", "临床确认人", "Link", options="User", read_only=1, no_copy=1),
    f("reviewed_at", "临床确认时间", "Datetime", read_only=1, no_copy=1),
    f("review_comment", "临床确认意见", "Small Text", read_only=1, no_copy=1),
    f("signature_verified", "CA 签章已验证", "Check", read_only=1, no_copy=1, default="0"),
    f("signature_provider", "签章服务商", read_only=1, no_copy=1),
    f("signature_reference", "签章证据编号", read_only=1, no_copy=1),
    f("signed_by", "签署人", "Link", options="User", read_only=1, no_copy=1),
    f("signed_at", "签署时间", "Datetime", read_only=1, no_copy=1),
    f("order_digest", "签署内容摘要", read_only=1, no_copy=1),
    f("content_schema", "签署内容版本", read_only=1, no_copy=1, hidden=1),
]
permissions = []
for role in ROLES:
    p = dict(role=role, read=1, select=1, report=1, print=1)
    if role in ("Rehab Manager", "Rehab Physician"):
        p.update(create=1, write=1)
    elif role == "Rehab Clinical Reviewer":
        p.update(write=1)
    permissions.append(p)
save("Rehab Order", fields, permissions, autoname="format:RHB-ORD-{YYYY}-{#####}", title_field="patient_name", search_fields="patient,patient_name,therapy_type", naming_rule="Expression")

event_fields = [
    f("rehab_order", "康复医嘱", "Link", options="Rehab Order", reqd=1, read_only=1, in_list_view=1, search_index=1),
    f("action", "操作", read_only=1, in_list_view=1),
    f("from_status", "原状态", read_only=1), f("to_status", "新状态", read_only=1),
    f("actor", "操作人", "Link", options="User", read_only=1, in_list_view=1),
    f("event_time", "操作时间", "Datetime", read_only=1, in_list_view=1),
    f("comment", "说明", "Small Text", read_only=1),
    f("order_digest", "医嘱内容摘要", read_only=1),
]
save("Rehab Order Event", event_fields, [dict(role=r, read=1, select=1) for r in ROLES if r != "Rehab Nurse"], autoname="hash", naming_rule="Random", track_seen=0)
save("Rehab Settings", [
    f("require_clinical_signature", "治疗及计费须完成临床签章验证", "Check", read_only=1, default="1"),
    f("ca_status", "CA 接口状态", "Select", options="Not Configured", default="Not Configured", read_only=1),
    f("his_status", "HIS 接口状态", "Select", options="Not Configured", default="Not Configured", read_only=1),
    f("phase_note", "当前阶段", "HTML", options="<p>已提供医嘱录入、临床确认和执行计费控制。HIS 与 CA 厂商尚未确定；正式验签接通前不会放行治疗或计费。</p>"),
], [dict(role=r, read=1) for r in ("Rehab Manager", "Rehab Auditor")], issingle=1)
