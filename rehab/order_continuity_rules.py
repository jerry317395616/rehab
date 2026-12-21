"""Hospital-local calendar rules for new long-term orders. No mutations."""

from datetime import date, timedelta


def earliest(mode, today, end, stop):
    if mode == "renew":
        if stop:
            raise ValueError("原医嘱已登记停止，不能续开。请核对停嘱后办理调整。")
        return max(today, end + timedelta(days=1))
    if mode != "adjust":
        raise ValueError("请选择续开或调整。")
    # A date-only order is active from midnight. Do not round a stop down.
    if stop:
        return max(today, stop.date() + timedelta(days=1))
    return None


def validate_change(item, source, first, complete):
    ref = item["continuation"]
    if any(k in item for k in ("plan_ref", "reuse_order", "assigned_therapist")):
        raise ValueError("续开和调整须独立新开，不能复用、绑定方案行或沿用执行人。")
    if (
        item.get("order_term") != "Long Term"
        or item.get("order_item") != source["order_item"]
        or item.get("therapy_type") != source["therapy_type"]
        or item.get("care_setting") != source["care_setting"]
    ):
        raise ValueError("续开或调整须保留原长期医嘱的治疗项目、医嘱项目和执行场景。")
    reason = ref.get("reason")
    if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 2000:
        raise ValueError("请填写本次续开或调整的临床依据，最多 2000 字。")
    if not complete:
        return
    if not first:
        raise ValueError("调整单可先保存草稿。请单独办理原医嘱停止，再核对停止时间后提交。")
    start = item.get("start_date")
    if not isinstance(start, str) or date.fromisoformat(start) < first:
        raise ValueError(f"新医嘱最早可从 {first} 生效，请核对原医嘱和医院日期。")


def attention(row, today):
    if row.get("stop_state") == "Stopped":
        return []
    status = row.get("status")
    if status == "Rejected":
        return ["退回待处理"]
    if status not in ("Authorized", "Pending Review", "Awaiting Signature"):
        return []
    stage = row.get("execution_stage")
    if stage == "Completed":
        return []
    alerts = []
    if stage == "Interrupted":
        alerts.append("治疗中断")
    if stage == "Ended":
        alerts.append("治疗待提交")
    if row.get("stop_state") == "Scheduled":
        return alerts + ["已登记停嘱"]
    if status == "Pending Review" and row.get("can_review"):
        alerts.append("待本人复核")
    items = row.get("order_items") or []
    end = items[0].get("end_date") if items else None
    if not end:
        return alerts + ["有效期待核对"]
    days = (date.fromisoformat(end) - today).days
    if days < 0:
        alerts.append("已过期")
    elif days == 0:
        alerts.append("今日到期")
    elif days <= 3 and row.get("order_term") == "Long Term":
        alerts.append(f"{days} 天后到期")
    return alerts
