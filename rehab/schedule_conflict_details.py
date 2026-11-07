"""Label verified booking guards without revealing another patient's booking."""

from contextlib import contextmanager

import frappe

from rehab.optimization_conflicts import entry


class FrequencyConflict(frappe.ValidationError):
    pass


class SlotConflict(frappe.ValidationError):
    def __init__(self, message, conflicts):
        super().__init__(message)
        self.conflicts = conflicts


@contextmanager
def guard(details, order, kind, name):
    try:
        yield
    except frappe.ValidationError as error:
        if not details or isinstance(error, SlotConflict):
            raise
        raise SlotConflict(str(error), [entry(order.name, kind, name, str(error))]) from error


def occupied(order, staff, room, equipment, rows, message, details):
    if not rows:
        return
    if not details:
        frappe.throw(message)
    from rehab.patient_history_scope import expanded

    patients = set(expanded([order.patient]))
    sources = (
        ("Patient", order.patient, any(row.get("patient") in patients for row in rows)),
        ("Staff", staff, any(staff in (row.get("assigned_to"), row.get("user_id")) for row in rows)),
        ("Room", room, any(row.get("room") == room for row in rows)),
        ("Equipment", equipment, equipment and any(row.get("equipment") == equipment for row in rows)),
    )
    raise SlotConflict(message, [entry(order.name, kind, name, message) for kind, name, found in sources if found])
