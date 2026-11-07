"""Priority-ordered repair with the same hard constraints as full solving."""

from collections import defaultdict
from time import monotonic


def subset(payload, orders):
    result = dict(payload)
    result["jobs"] = [job for job in payload["jobs"] if job["order"] in orders]
    result["prescriptions"] = {key: value for key, value in payload.get("prescriptions", {}).items() if key in orders}
    result["appointments"] = {
        key: value for key, value in payload.get("appointments", {}).items() if value["order"] in orders
    }
    result["group_limits"] = {
        key: {**value, "orders": [name for name in value["orders"] if name in orders]}
        for key, value in payload.get("group_limits", {}).items() if orders.intersection(value["orders"])
    }
    return result


def suggest(payload, solve, deadline):
    groups = defaultdict(list)
    for job in payload["jobs"]:
        groups[job["order"]].append(job)
    ordered = sorted(groups, key=lambda name: -groups[name][0]["priority"])
    selected, decisions, chosen = set(), {}, []
    failed = {}
    status = None
    for order in ordered:
        jobs = groups[order]
        if any(not job["variants"] for job in jobs):
            decisions[order] = "NoCandidates"
            continue
        if monotonic() >= deadline:
            decisions[order] = "Unresolved"
            continue
        trial = selected | {order}
        result = solve(subset(payload, trial), deadline)
        if result["status"] in ("OPTIMAL", "FEASIBLE"):
            selected.add(order)
            chosen = result["assignments"]
            status = result["status"]
        elif result["status"] == "INFEASIBLE":
            decisions[order] = "Conflict"
            failed[order] = trial
        else:
            decisions[order] = "Unresolved"
            # An unresolved higher-priority order must not be passed over.
            break
    # A comparison can prove frequency involvement. Its assignments are discarded.
    frequency = []
    for order, trial in failed.items():
        if monotonic() >= deadline:
            break
        diagnostic = solve(subset(payload, trial), deadline, ignore_frequency=True)
        if diagnostic["status"] in ("OPTIMAL", "FEASIBLE"):
            frequency.append(order)
    return dict(status=status, assignments=chosen, frequency=frequency,
                deferred={order: decisions.get(order, "Unresolved") for order in ordered if order not in selected})
