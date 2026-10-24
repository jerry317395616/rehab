"""Pure, deterministic scheduling rules. All intervals use the site's local time."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta

ACTIVE = ("Scheduled", "Accepted")
CLOSED = ("Completed", "Not Completed", "Cancelled")
_operation = ContextVar("rehab_scheduling_operation", default=None)


@contextmanager
def scheduling_operation(value):
    token = _operation.set(value)
    try:
        yield
    finally:
        _operation.reset(token)


def operation():
    return _operation.get()


def interval(start, end):
    def parse(value):
        if isinstance(value, datetime):
            result = value
        elif isinstance(value, str):
            try:
                result = datetime.fromisoformat(value)
            except ValueError:
                raise ValueError("排程日期时间无效。") from None
        else:
            raise ValueError("请填写完整的开始和结束时间。")
        if result.tzinfo is not None or result.second or result.microsecond:
            raise ValueError("请使用站点本地时间，精确到分钟。")
        return result
    start, end = parse(start), parse(end)
    if end <= start or end - start > timedelta(hours=12):
        raise ValueError("结束时间须晚于开始时间，单次排程不能超过 12 小时。")
    if start.date() != end.date():
        raise ValueError("单次治疗须在同一天内完成；跨日班次请拆分。")
    return start, end


def overlaps(start, end, other_start, other_end):
    return start < other_end and end > other_start


def candidates(start, end, duration, step=15):
    start, end = interval(start, end)
    if isinstance(duration, bool) or not isinstance(duration, int) or not 5 <= duration <= 720:
        raise ValueError("治疗时长须为 5 至 720 分钟的整数。")
    cursor = start
    while cursor + timedelta(minutes=duration) <= end:
        yield cursor, cursor + timedelta(minutes=duration)
        cursor += timedelta(minutes=step)


def transition(status, action, *, assignee=False, manager=False):
    if status not in ACTIVE:
        raise ValueError("该治疗任务已关闭，不能重复操作。")
    if action == "accept" and status == "Scheduled" and assignee:
        return "Accepted"
    if action == "complete" and status == "Accepted" and assignee:
        return "Completed"
    if action == "not_completed" and assignee:
        return "Not Completed"
    if action == "cancel" and manager:
        return "Cancelled"
    if action in ("reschedule", "transfer") and manager:
        return "Scheduled"
    raise ValueError("当前状态或执行人不允许此操作。")
