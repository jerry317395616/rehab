"""Closed query/report grammar. No user supplied SQL or field expressions."""
import json
from datetime import date,datetime
from rehab.assessment_rules import validate_note

DIMENSIONS={"staff":"completed_by","project":"therapy_type","department":"department","company":"company","care_setting":"care_setting"}
DIMENSION_LABELS={"staff":"实际执行人","project":"治疗项目","department":"科室","company":"机构","care_setting":"诊疗场景"}
PERIODS={"day":"%Y-%m-%d","week":"%x-W%v","month":"%Y-%m","year":"%Y"}


def dimensions(value):
    if value is None or value=="":return ["staff","project"]
    if isinstance(value,str):
        try:value=json.loads(value)
        except ValueError:raise ValueError("统计维度不是有效数据。") from None
    if not isinstance(value,list) or not 1<=len(value)<=len(DIMENSIONS) or any(not isinstance(k,str) or k not in DIMENSIONS for k in value) or len(set(value))!=len(value):
        raise ValueError("请选择 1 至 5 个不重复的护理统计维度。")
    return list(value)


def period(value):
    if not isinstance(value,str) or value not in PERIODS:raise ValueError("统计周期无效。")
    return value


def keyword(value):
    value=validate_note("" if value is None else value,"检索词",maximum=100)
    return value.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")


def date_value(value,label="日期",required=False):
    if value is None or value=="":
        if required:raise ValueError("请填写"+label+"。")
        return None
    if isinstance(value,datetime):return value.date()
    if isinstance(value,date):return value
    if isinstance(value,str) and len(value)==10:
        try:return date.fromisoformat(value)
        except ValueError:pass
    raise ValueError(label+"须为有效的年-月-日日期。")


def report_view(title,cycle,selected):
    title=validate_note(title or "","统计视图名称",required=True,maximum=80)
    return {"title":title,"period":period(cycle),"dimensions":dimensions(selected)}


def order_names(value):
    if isinstance(value,str):
        try:value=json.loads(value)
        except ValueError:raise ValueError("待打印医嘱列表无效。") from None
    if not isinstance(value,list) or not 1<=len(value)<=50 or any(not isinstance(v,str) or not v or len(v)>140 for v in value) or len(set(value))!=len(value):
        raise ValueError("请选择 1 至 50 条不重复的长期医嘱。")
    return value
