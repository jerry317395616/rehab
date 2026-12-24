"""Order-level counts for the treating prescriber, never native record access."""

from collections import defaultdict

import frappe
from frappe.utils import now_datetime

from rehab import doctor_overview, assignment_api
from rehab.schedule_view_rules import OCCUPIED, treatment_progress


def _owned(visit, orders):
    from rehab import doctor_workstation as station

    user = frappe.session.user
    if not orders or not station.S.doctor() or user == 'Administrator':
        return {}
    field = {'Patient Encounter': 'practitioner', 'Inpatient Record': 'primary_practitioner'}.get(visit.doctype)
    if not field or not visit.get(field) or visit.docstatus == 2:
        return {}
    if visit.get(field) not in {d.name for d in station.identities(visit.company)}:
        return {}
    # Inputs must come from native_row on already individually readable orders.
    return {o.name: o for o in orders if o.requested_by == user and o.status == 'Authorized'
            and o.docstatus != 2 and (o.patient, o.company) == (visit.patient, visit.company)
            and not (o.patient_encounter and o.inpatient_record)
            and (o.patient_encounter if field == 'practitioner' else o.inpatient_record) == visit.name}


def summaries(visit, orders):
    """The only unfiltered reads below are aggregates bound to checked orders.
    Never expose session text, task/record IDs, staff accounts or routing notes.
    """
    owned = _owned(visit, orders)
    if not owned:
        return {}
    grouped = []
    invalid = set()
    for doctype, extra, filters in (
        ('Rehab Treatment Task', ['status', 'therapy_session', 'starts_at', 'ends_at'],
         {'status': ['in', sorted(OCCUPIED)]}),
        ('Therapy Session', ['docstatus', 'rehab_treatment_task'], {'docstatus': ['!=', 2]}),
    ):
        rows = frappe.get_all(doctype, filters={'rehab_order': ['in', list(owned)], **filters},
                              fields=['name', 'rehab_order', 'patient', 'company', 'therapy_type', *extra],
                              limit_page_length=20001)
        if len(rows) > 20000:
            return {}
        group = defaultdict(list)
        for item in rows:
            order = owned[item.rehab_order]
            if (item.patient, item.company, item.therapy_type) != (order.patient, order.company, order.therapy_type):
                invalid.add(order.name)
            group[order.name].append(item)
        grouped.append(group)
    tasks, sessions = grouped
    result = {}
    for name, order in owned.items():
        if name in invalid:
            continue
        bookings = tasks[name]
        try:
            counts = treatment_progress(bookings, sessions[name], order.sessions_planned)
        except (ValueError, TypeError):
            continue
        if counts['remaining'] + counts['used'] != counts['planned']:
            continue
        booked = [t for t in bookings if t.status in ('Scheduled', 'Accepted')]
        now = now_datetime()
        upcoming = [str(t.starts_at) for t in booked if t.ends_at and t.ends_at > now and t.starts_at]
        result[name] = dict(
            progress={k: counts[k] for k in ('planned', 'completed', 'reserved', 'remaining')},
            stage=doctor_overview.execution_stage(bookings, counts),
            booked=len(booked), next_start=min(upcoming, default=None),
            overdue=sum(bool(t.ends_at and t.ends_at <= now) for t in booked),
            submitted=sum(t.docstatus == 1 for t in sessions[name]),
        )
    return result


def assignment_status(order):
    now = now_datetime()
    context = assignment_api.context(order)
    if context['current']:
        return '已分派'
    if any(r.action == 'Set' and r.effective_from > now for r in context['history']):
        return '待生效'
    return '未分派'
