"""Point out omissions for physician verification, never infer a diagnosis from prose."""
import re

LABELS = {
    "主诉": ("主诉",),
    "现病史": ("现病史", "病史", "病情变化", "复诊病史"),
    "既往史": ("既往史",),
    "体格检查": ("体格检查", "体检", "查体"),
    "辅助检查": ("辅助检查结果", "辅助检查"),
    "诊断": ("初步诊断", "临床诊断", "诊断", "康复诊断"),
    "处理意见": ("治疗及处理意见", "处理意见", "治疗意见", "处理", "治疗方案", "诊疗计划"),
}
EXTRA = ("康复专科评估", "专科检查", "随诊安排", "随访安排", "医师签名", "医生签名", "签署日期")
TOKENS = {alias: field for field, aliases in LABELS.items() for alias in aliases}
MARKS = re.compile(
    r"(?:^|[\n\t])[ \u3000]*(" + "|".join((*TOKENS, *EXTRA)) + r")"
    r"(?:[ \u3000]*[（(][^）)\n\t]*[）)])?[ \u3000]*(?=[:：\s]|$)[:：]?"
)


def omissions(text, follow_up):
    """Report only recognisable sections. Free-form notes still require human review."""
    found = set()
    parts = MARKS.split(text)
    for label, content in zip(parts[1::2], parts[2::2]):
        if label not in TOKENS:
            continue
        value = re.sub(r"[\s_：:—-]+", "", content)
        if value not in ("", "请填写", "请输入", "待填写", "待补充", "主要症状持续时间", "主要症状及持续时间",
                          "复诊补充病情变化", "相关疾病及手术史", "阳性及必要阴性体征",
                          "检查日期及主要结果", "含康复目标与计划"):
            found.add(TOKENS[label])
    return [field for field in LABELS if field not in found and not (follow_up and field == "既往史")]


def visit_state(docstatus, status, started, work):
    if docstatus == 2 or status == "Cancelled":
        return "cancelled"
    if docstatus == 1 or status == "Completed":
        return "completed"
    if status == "Ordered":
        return "active"
    if status not in ("Open", "", None):
        return "other"
    return "active" if started or work else "waiting"
