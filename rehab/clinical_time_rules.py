"""Clinical chronology shared by execution validation and print readiness."""
from datetime import datetime,date


def timestamp(value,label):
    if isinstance(value,datetime):return value
    if isinstance(value,date):return datetime.combine(value,datetime.min.time())
    if isinstance(value,str):
        try:return datetime.fromisoformat(value)
        except ValueError:pass
    raise ValueError(label+"不是有效时间。")


def validate_chronology(order,now,execution_at=None):
    now=timestamp(now,"当前时间")
    submitted=timestamp(order.get("submitted_at"),"医嘱提交时间")
    reviewed=timestamp(order.get("reviewed_at"),"临床确认时间")
    signed=timestamp(order.get("signed_at"),"签章时间")
    values=[now,submitted,reviewed,signed]
    execution=timestamp(execution_at,"实际执行时间") if execution_at is not None else None
    if execution is not None:values.append(execution)
    if any(value.utcoffset()!=now.utcoffset() for value in values):
        raise ValueError("医嘱时间的时区不一致，请核对签章来源与站点时区。")
    if not submitted<=reviewed<=signed<=now:
        raise ValueError("医嘱提交、临床确认与签章时间顺序无效，不能执行治疗或计费。")
    if execution is not None:
        if execution<signed:raise ValueError("实际执行时间不能早于临床确认和 CA 签章时间。")
        for key,label,operation in (("start_date","开始",lambda actual,bound:actual<bound),("end_date","结束",lambda actual,bound:actual>bound)):
            if order.get(key) and operation(execution.date(),timestamp(order.get(key),label+"日期").date()):
                raise ValueError("实际执行日期超出医嘱有效日期。")
