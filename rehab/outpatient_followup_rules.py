"""One physician-owned follow-up timeline per closed outpatient course."""

from rehab.followup_rules import day, exact, record, text, timestamp

FIELDS = {
    "draft": ("title", "purpose", "basis", "due_on"),
    "activate": ("confirmed",),
    "schedule": ("due_on", "reason"),
    "contact": ("values", "next_on", "confirmed"),
    "review": ("reason", "encounter"),
    "close": ("reason",),
    "withdraw": ("reason",),
}


def transition(plan, action, data, now, closed_at):
    if action not in FIELDS:
        raise ValueError("请选择可用的随访操作。")
    exact(data, FIELDS[action], "门诊随访")
    status = plan.get("status")
    due = plan.get("due_on")
    revisit = plan.get("revisit_on")
    if status in ("Closed", "Withdrawn"):
        raise ValueError("本计划已结束，不能继续操作。")
    if action != "draft" and not status:
        raise ValueError("请先建立随访草稿。")
    if action in ("activate", "draft") and status not in (None, "Draft"):
        raise ValueError("计划已经启用。")
    if action not in ("draft", "withdraw", "activate") and status != "Active":
        raise ValueError("请先核对联系依据并启用随访计划。")
    if "confirmed" in data and data["confirmed"] is not True:
        raise ValueError("请确认已核对患者和随访资料。")

    def future(value):
        date = day(value)
        if date < now.date() or date < closed_at.date():
            raise ValueError("待联系日期不能早于医院当日或疗程结案日期。")
        return str(date)

    detail = {}
    if "reason" in data:
        detail["reason"] = text(data["reason"], "办理说明", 2000)
    if action == "draft":
        status = "Draft"
        due = future(data["due_on"])
        detail.update(
            title=text(data["title"], "随访名称", 140),
            purpose=text(data["purpose"], "随访重点", 2000),
            basis=text(data["basis"], "联系依据", 2000),
        )
    elif action == "activate":
        due = future(due)
        status = "Active"
    elif action == "schedule":
        due = future(data["due_on"])
    elif action == "contact":
        if not due:
            raise ValueError("请先安排联系日期。")
        values = record(data["values"], [], complete=True)
        at = timestamp(values["performed_at"])
        if at < max(closed_at, timestamp(plan["activated_at"])) or at > now:
            raise ValueError("实际联系时间须在计划启用后且不晚于当前医院时间。")
        if plan.get("last_contact") and at <= timestamp(plan["last_contact"]):
            raise ValueError("本次联系须晚于上一次记录。")
        if at.date() < day(due) and not values["early_reason"]:
            raise ValueError("请填写提前随访原因。")
        if values.get("revisit_on"):
            if revisit:
                raise ValueError("上次复诊提醒尚未核对，不能直接覆盖。")
            revisit = values["revisit_on"]
        next_on = data["next_on"]
        if next_on and values["outcome"] in ("Declined", "Unable"):
            raise ValueError("本次联系未完成，请另行核对后安排补访。")
        due = future(next_on) if next_on else (due if values["outcome"] == "NoAnswer" else None)
        detail["values"] = values
    elif action == "review":
        if not revisit:
            raise ValueError("没有待处理的复诊提醒。")
        detail["encounter"] = text(data["encounter"], "复诊接诊编号", 140, required=False)
        detail["reviewed_on"] = revisit
        revisit = None
    elif action == "close":
        if due or revisit:
            raise ValueError("请先完成待办及复诊核对，停止联系请单独办理。")
        status = "Closed"
    elif action == "withdraw":
        status, due, revisit = "Withdrawn", None, None
    return dict(action=action, status=status, due_on=due, revisit_on=revisit, **detail)
