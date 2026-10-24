"""Original recording fields; classification follows the 2026 national handbook.

These are configuration drafts, not treatment prescriptions or clinical approvals.
No clinical procedure, dosage, needle location or contraindication is generated.
"""
VERSION = "2026.10.24"
SOURCE = "https://wjw.fujian.gov.cn/jggk/csxx/zyyglcszyyglj/yzgl/202610/t20261016_7226242.htm"
REFERENCE = "分类依据：国家中医药管理局《基层中医适宜技术手册（2026版）》目录。记录字段为系统初拟，使用前由院内按实际项目修订审核。"


def field(label, kind="Text", required=True, unit=""):
    return {"field_label": label, "value_type": kind, "is_required": int(required), "unit": unit}


COMMON = [field("操作前患者状态与风险核对"), field("实际治疗部位及侧别"), field("实际技术名称及实施内容")]
CATEGORIES = [
    ("TCM01", "针刺类技术", [field("本次选穴", "Acupoints"), field("器具规格与追溯信息"), field("实际留针时间", "Number", unit="分钟"), field("起针及器具清点结果")]),
    ("TCM02", "推拿类技术", [field("实际采用手法及部位"), field("操作后局部及功能观察")]),
    ("TCM03", "刮痧砭术类技术", [field("器具及介质"), field("操作后皮肤观察")]),
    ("TCM04", "拔罐类技术", [field("器具、介质及实际方式"), field("实际操作持续时间", "Number", unit="分钟"), field("去罐后皮肤观察")]),
    ("TCM05", "灸类技术", [field("实际施灸方式及材料"), field("施灸穴位", "Acupoints", required=False), field("实际操作持续时间", "Number", unit="分钟"), field("皮肤及热感观察")]),
    ("TCM06", "敷熨熏浴类技术", [field("实际材料与处方依据"), field("设备与实际参数"), field("皮肤及耐受观察")]),
    ("TCM07", "中医微创类技术", [field("操作项目与院内授权核对"), field("器具与无菌准备记录"), field("操作后局部及创面观察"), field("后续观察与交接事项")]),
    ("TCM08", "骨伤科技术", [field("本次实际手法与固定方式"), field("操作前后肢体状态观察"), field("固定材料与后续观察事项")]),
    ("TCM09", "肛肠科技术", [field("操作项目与院内授权核对"), field("器具、无菌准备与隐私保护记录"), field("操作后局部观察与交接事项")]),
    ("TCM10", "气功类技术", [field("实际功法与训练内容"), field("训练持续时间", "Number", unit="分钟"), field("训练耐受与指导内容")]),
    ("TCM11", "其他类技术", [field("实际项目与院内规范名称"), field("器具、材料及参数"), field("操作后观察与交接事项")]),
]


def blueprints():
    result = [{"id": code, "title": title + "记录", "category_name": title, "kind": "TCM",
        "version": VERSION, "source": SOURCE, "reference": REFERENCE,
        "fields": [dict(row) for row in COMMON + fields]} for code, title, fields in CATEGORIES]
    result.append({"id": "NURSE01", "title": "康复护理执行记录", "kind": "Nursing", "version": VERSION,
        "source": "", "reference": "系统初拟护理记录结构，须结合院内实际护理项目、资质及规范修订审核。",
        "fields": [field("操作前风险与状态核对"), field("实际护理内容、部位及材料"), field("实际观察结果"), field("健康教育与交接事项", required=False)]})
    return result
