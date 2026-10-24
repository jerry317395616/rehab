"""Generate only this app's clinical form and nursing DocTypes."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "rehab/rehab/doctype"
ROLES = ("Rehab Manager", "Rehab Physician", "Rehab Therapist", "Rehab Nurse", "Rehab Clinical Reviewer", "Rehab Auditor")


def field(name, label, kind="Data", options=None, **extra):
    return {"fieldname": name, "label": label, "fieldtype": kind,
        **({"options": options} if options else {}), **extra}


def write(name, fields, *, master=False, child=False, **extra):
    slug = name.lower().replace(" ", "_"); path = ROOT / slug; path.mkdir(exist_ok=True)
    (path/"__init__.py").touch()
    for row in fields:
        if row["fieldname"] in ("company", "patient", "therapy_type", "treatment_task", "nursing_task", "assigned_to", "status", "completed_at", "due_at", "completed_by","care_course"):
            row["search_index"] = 1
    permissions = [] if child else [{"role": role, "read": 1, "select": 1,
        **({"create": 1, "write": 1} if master and role == "Rehab Manager" else {})} for role in ROLES]
    data = {"doctype": "DocType", "name": name, "module": "Rehab", "custom": 0, "engine": "InnoDB",
        "track_changes": 1, "allow_rename": 0, "autoname": "hash", "sort_field": "modified", "sort_order": "DESC",
        "istable": int(child), "field_order": [row["fieldname"] for row in fields], "fields": fields,
        "permissions": permissions, **extra}
    (path/(slug+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=1)+"\n",encoding="utf-8")


write("Rehab TCM Category", [field("category_name","中医项目类别",reqd=1,in_list_view=1),
    field("category_code","类别编码",reqd=1),field("category_key","类别唯一键",unique=1,hidden=1,read_only=1),field("company","所属机构","Link","Company",reqd=1),
    field("enabled","启用","Check",default="1"),field("description","类别说明","Small Text")],master=True,title_field="category_name")

write("Rehab Acupoint", [field("entry_name","词条名称",reqd=1,in_list_view=1),
    field("entry_kind","词条类型","Select","Meridian\nBody\nEar",reqd=1,in_list_view=1),
    field("standard_code","标准或扩展编码",reqd=1,in_list_view=1),field("company","所属机构","Link","Company",reqd=1),
    field("entry_key","词条唯一键",unique=1,hidden=1,read_only=1),
    field("meridian","所属经络","Link","Rehab Acupoint"),field("aliases","别名","Small Text"),field("pinyin","拼音检索"),
    field("source_reference","字典来源与授权依据","Small Text",reqd=1),field("source_version","来源版本",reqd=1),
    field("reviewed_by","核验人","Link","User",read_only=1),field("reviewed_at","核验时间","Datetime",read_only=1),
    field("review_note","最近核验说明","Small Text",read_only=1),
    field("enabled","核验后启用","Check",default="0",read_only=1)],master=True,title_field="entry_name",search_fields="entry_name,standard_code,pinyin")

write("Rehab Clinical Field", [field("field_key","字段编号",read_only=1,hidden=1),
    field("field_label","记录项目",reqd=1,in_list_view=1),field("value_type","录入类型","Select","Text\nNumber\nChoice\nCheck\nAcupoints",reqd=1,in_list_view=1),
    field("is_required","必填","Check",in_list_view=1),field("unit","单位"),field("use_bounds","校验数值范围","Check"),
    field("minimum_value","最小值","Float"),field("maximum_value","最大值","Float"),field("choices","选项，每行一个","Small Text")],child=True)

write("Rehab Clinical Template", [field("template_title","表单名称",reqd=1,in_list_view=1),
    field("company","所属机构","Link","Company",reqd=1),field("kind","业务类型","Select","TCM\nNursing",reqd=1,in_list_view=1),
    field("therapy_type","治疗项目","Link","Therapy Type",reqd=1,in_list_view=1),field("category","中医分类","Link","Rehab TCM Category"),
    field("form_fields","专项记录字段","Table","Rehab Clinical Field",reqd=1),field("clinical_reference","院内临床规范或表单依据","Small Text"),
    field("family_key","版本族",read_only=1,hidden=1),field("revision","版本号","Int",default="1",read_only=1,in_list_view=1),
    field("version_key","版本唯一键",unique=1,hidden=1,read_only=1),
    field("previous_template","上一版本","Link","Rehab Clinical Template",read_only=1),
    field("status","状态","Select","Draft\nPublished\nSuperseded\nWithdrawn",default="Draft",read_only=1,in_list_view=1),
    field("schema_json","已核验表单结构","Code","JSON",read_only=1,hidden=1),field("schema_digest","版本摘要",read_only=1,hidden=1),
    field("reviewed_by","临床审核人","Link","User",read_only=1),field("reviewed_at","临床审核时间","Datetime",read_only=1),
    field("review_note","临床审核说明","Small Text",read_only=1)],master=True,title_field="template_title",search_fields="template_title,therapy_type")

fields = [field("treatment_task","治疗任务","Link","Rehab Treatment Task",reqd=1),
    field("care_course","康复疗程","Link","Rehab Care Course"),field("course_session_index","疗程内执行序号","Int"),
    field("record_schema","执行记录内容版本",hidden=1),
    field("nursing_task","护理任务","Link","Rehab Nursing Task"),field("kind","记录类型","Select","TCM\nNursing",reqd=1,in_list_view=1),
    field("rehab_order","康复医嘱","Link","Rehab Order",reqd=1),field("patient","患者","Link","Patient",reqd=1),
    field("patient_name","患者姓名",in_list_view=1),field("company","所属机构","Link","Company",reqd=1),
    field("department","科室","Link","Medical Department",reqd=1),field("care_setting","诊疗场景"),
    field("therapy_type","治疗项目","Link","Therapy Type",reqd=1,in_list_view=1),field("template","已核验表单","Link","Rehab Clinical Template",reqd=1),
    field("recorded_by","执行记录人","Link","User",reqd=1),field("status","记录状态","Select","Draft\nSubmitted\nCancelled",default="Draft",in_list_view=1),
    field("schema_snapshot","表单版本快照","Code","JSON",hidden=1),field("template_digest","模板摘要",hidden=1),
    field("answers_json","专项记录数据","Code","JSON",hidden=1),field("point_snapshots","选穴快照","Code","JSON",hidden=1),
    field("actual_start","实际开始","Datetime"),field("actual_end","实际结束","Datetime"),
    field("outcome","本次疗效与执行结论","Small Text"),field("adverse_event","发生不良事件","Select","\nNo\nYes"),
    field("adverse_notes","不良事件经过与处置","Small Text"),field("submitted_at","提交时间","Datetime"),
    field("content_digest","归档内容摘要",hidden=1),field("signature_status","记录多方签章状态",default="Not Connected"),
    field("cancel_reason","取消原因","Small Text"),field("cancelled_by","取消人","Link","User"),field("cancelled_at","取消时间","Datetime")]
for row in fields:row["read_only"]=1
write("Rehab Clinical Record",fields,is_submittable=1,title_field="patient_name",search_fields="patient_name,therapy_type,rehab_order")

fields=[field("treatment_task","治疗任务","Link","Rehab Treatment Task",reqd=1),field("rehab_order","康复医嘱","Link","Rehab Order",reqd=1),
    field("patient","患者","Link","Patient",reqd=1),field("patient_name","患者姓名",in_list_view=1),field("company","所属机构","Link","Company",reqd=1),
    field("department","科室","Link","Medical Department",reqd=1),field("care_setting","诊疗场景"),field("therapy_type","治疗项目","Link","Therapy Type",reqd=1,in_list_view=1),
    field("assigned_to","护理执行人","Link","User",reqd=1,in_list_view=1),field("assigned_by","分派人","Link","User",reqd=1),
    field("due_at","任务时间","Datetime",reqd=1,in_list_view=1),field("requires_execution","需登记实际护理执行","Check",default="1"),
    field("status","护理状态","Select","Assigned\nVerified\nMismatch\nCompleted\nNot Completed\nCancelled",default="Assigned",in_list_view=1),
    field("identity_checked","患者身份已核对","Check"),field("project_checked","项目已核对","Check"),field("frequency_checked","频次已核对","Check"),
    field("checked_by","核对人","Link","User"),field("checked_at","核对时间","Datetime"),field("check_note","核对说明","Small Text"),
    field("his_check_status","HIS 核对状态",default="Not Connected"),field("completed_by","实际执行人","Link","User"),field("completed_at","完成时间","Datetime"),
    field("close_reason","未完成或取消原因","Small Text"),field("closed_by","关闭人","Link","User"),field("closed_at","关闭时间","Datetime"),
    field("request_key","派工请求键",unique=1,hidden=1),field("request_payload_digest","请求摘要",hidden=1)]
for row in fields:row["read_only"]=1
write("Rehab Nursing Task",fields,title_field="patient_name",search_fields="patient_name,therapy_type,rehab_order")

fields=[field("nursing_task","护理任务","Link","Rehab Nursing Task",reqd=1),field("action","操作",reqd=1,in_list_view=1),
    field("actor","操作人","Link","User",reqd=1),field("event_time","操作时间","Datetime",reqd=1,in_list_view=1),
    field("from_status","原状态"),field("to_status","新状态"),field("reason","说明","Small Text")]
fields.extend([field("before_snapshot","核对前快照","Code","JSON"),field("after_snapshot","核对后快照","Code","JSON")])
for row in fields:row["read_only"]=1
write("Rehab Nursing Event",fields)
