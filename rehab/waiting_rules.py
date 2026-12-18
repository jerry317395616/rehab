"""Administrative queue events are independent from therapy task check-ins."""

EVENTS = {
    "arrive": "waiting",
    "call": "called",
    "recall": "called",
    "miss": "missed",
    "absent": "absent",
    "requeue": "waiting",
    "priority": "waiting",
    "tail": "waiting",
    "withdraw": "withdrawn",
    "redirect": "waiting",
    "redirect_signed": "waiting",
}
REASONS = {"miss", "absent", "requeue", "priority", "tail", "withdraw", "redirect"}


def state(native, event, strict):
    if native in ("completed", "active", "other"):
        return native
    if native == "cancelled":
        return "withdrawn" if event == "withdraw" else native
    if native != "waiting":
        return native
    if event == "redirect":
        event = None
    return EVENTS.get(event, "registered" if strict else "waiting")


def options(current, arrived, *, today, linked):
    if current == "called":
        return ["recall", "miss", "requeue"] if today else ["miss"]
    if current not in ("registered", "waiting", "missed", "absent"):
        return []
    result = []
    if current in ("missed", "absent"):
        if today:
            result.append("requeue")
    else:
        if today:
            if not arrived:
                result.append("arrive")
            elif current == "waiting":
                result.extend(["call", "priority", "tail"])
        if not arrived:
            result.append("absent")
    if not linked:
        if current in ("waiting", "registered"):
            result.append("redirect")
        result.append("withdraw")
    return result


def rank(phase, event, joined_at, key):
    order = {"called": 0, "waiting": 2, "registered": 3, "active": 4, "missed": 5, "absent": 6}
    priority = 1 if phase == "waiting" and event == "priority" else order.get(phase, 7)
    return priority, joined_at, key
