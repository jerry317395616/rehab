"""On-demand projection of one reviewed version using the workstation reservation ledger."""

import json
from collections import Counter

from frappe.utils import now_datetime

from rehab import charge_access as access, clinical_v8_store as store, doctor_pathway as pathway
from rehab import doctor_workstation as station, patient_course_console as course, plan_execution
from rehab.function_access import business_whitelist
from rehab.protocol_api import version


def _order(plan, name):
    order, row, key = station.read_record(name, "Rehab Order")
    if (order.patient, order.company, key) != (plan.patient, plan.company, plan.encounter_key):
        store.deny()
    return row


def _rows(plan, visit):
    items = json.loads(plan.content_json)["items"]
    links = {x["line"]: x["order"] for x in plan_execution._links(plan)}
    counts = Counter(links.values())
    orders = {}
    for name in counts:
        row = pathway.visible(lambda: _order(plan, name))
        if row:
            orders[name] = row
    pathway.visible(
        lambda: station._add_progress(visit, list(orders.values()), include_bookings=True)
    )
    lines = []
    for i, item in enumerate(items, 1):
        line = dict(
            line=i, project=item["therapy_type"], sessions=item["sessions"], ends_on=item["ends_on"]
        )
        lines.append(line)
        if i not in links:
            line["state"] = "unlinked"
            continue
        order = orders.get(links[i])
        if not order or order["order_items"][0]["therapy_type"] != line["project"]:
            line["state"] = "restricted"
            continue
        line.update(
            order=order["name"],
            status=order["status"],
            stop=order.get("stop_state"),
            stage=order.get("execution_stage"),
        )
        if counts[links[i]] > 1:
            line["state"] = "shared"
        elif order["sessions"] != item["sessions"]:
            line["state"] = "different"
        elif order["status"] != "Authorized":
            line["state"] = "inactive"
        elif order.get("progress") is None:
            line["state"] = "incomplete"
            line["booked"] = order.get("booked")
        else:
            line["state"] = "tracked"
            line["progress"] = order["progress"]
    return lines


@business_whitelist(methods=["GET"])
def view(patient, key, episode, name, modified):
    visit = course._visit(patient, key)
    store.context(patient, key, episode)
    plan = pathway._record(visit, key, episode, name, "Plan")
    version(plan, modified)
    if plan.status not in {"Effective", "Suspended", "Completed", "Exited", "Superseded"}:
        store.deny()
    rows = _rows(plan, visit)
    return access.no_store(
        dict(
            patient=patient,
            key=key,
            episode=episode,
            name=name,
            modified=str(plan.modified),
            now=str(now_datetime()),
            rows=rows,
        )
    )
