"""Approved HR records are authoritative without rewriting shift or treatment history."""
from rehab.function_access import business_functions
from collections import defaultdict

import frappe
from frappe.utils import get_datetime, getdate

from rehab.roster_absence_rules import leave_periods, partial, remaining, trip_period

LEAVE = "Leave Application"
TRAVEL = "Travel Request"
START = "rehab_leave_from_time"
END = "rehab_leave_to_time"


def install():
    if not frappe.db.exists("DocType", LEAVE):
        return
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields({LEAVE: [
        dict(fieldname=START, label="康复半天请假开始时间", fieldtype="Time", insert_after="half_day_date",
             depends_on="eval:doc.half_day==1", allow_on_submit=1, no_copy=1),
        dict(fieldname=END, label="康复半天请假结束时间", fieldtype="Time", insert_after=START,
             depends_on="eval:doc.half_day==1", allow_on_submit=1, no_copy=1),
    ]}, update=False)


def guard_hr_write(doc, method=None):
    """Serialize authoritative HR changes with bookings for the mapped therapist."""
    user = frappe.db.get_value("Employee", doc.employee, "user_id")
    if not user or "Rehab Therapist" not in business_functions(user):
        return
    from rehab.staff_project_scope import lock_account

    lock_account(user)
    if method == "before_cancel":
        return
    try:
        if doc.doctype == LEAVE and doc.status == "Approved" and doc.half_day:
            partial(doc.get(START), doc.get(END))
        if doc.doctype == TRAVEL:
            trip_period([(get_datetime(row.departure_date) if row.departure_date else None,
                          get_datetime(row.arrival_date) if row.arrival_date else None) for row in doc.itinerary])
    except (TypeError, ValueError):
        if doc.doctype == LEAVE:
            frappe.throw("请填写康复半天请假的具体起止时间，时长最多 12 小时。")
        frappe.throw("康复治疗师的出差行程须填写有效的出发和到达时间。")


def _leave_rows(start, end, users, companies, lock):
    if not frappe.db.table_exists(LEAVE):
        return []
    exact_fields = (f"a.{START} AS half_start,a.{END} AS half_end"
                    if frappe.db.has_column(LEAVE, START) and frappe.db.has_column(LEAVE, END)
                    else "NULL AS half_start,NULL AS half_end")
    return frappe.db.sql(
        f"""SELECT a.name,a.employee,a.company,e.user_id,a.from_date,a.to_date,a.half_day,a.half_day_date,
                   t.is_compensatory,t.include_holiday,{exact_fields}
            FROM `tabLeave Application` a JOIN tabEmployee e ON e.name=a.employee
            LEFT JOIN `tabLeave Type` t ON t.name=a.leave_type
            WHERE e.user_id IN %s AND a.company IN %s AND a.docstatus=1 AND a.status='Approved'
              AND a.from_date<=%s AND a.to_date>=%s
            ORDER BY a.name LIMIT 5001""" + (" LOCK IN SHARE MODE" if lock else ""),
        (users, companies, end.date(), start.date()), as_dict=True,
    )


def _travel_rows(start, end, users, companies, lock):
    if not frappe.db.table_exists(TRAVEL) or not frappe.db.table_exists("Travel Itinerary"):
        return []
    return frappe.db.sql(
        """SELECT a.name,COALESCE(NULLIF(a.company,''),e.company) AS company,e.user_id,i.departure_date,i.arrival_date
           FROM `tabTravel Request` a JOIN tabEmployee e ON e.name=a.employee
           JOIN `tabTravel Itinerary` i ON i.parent=a.name AND i.parenttype='Travel Request' AND i.parentfield='itinerary'
           WHERE e.user_id IN %s AND COALESCE(NULLIF(a.company,''),e.company) IN %s AND a.docstatus=1
             AND EXISTS(SELECT 1 FROM `tabTravel Itinerary` p WHERE p.parent=a.name
                 AND p.parenttype='Travel Request' AND p.parentfield='itinerary' AND p.departure_date<%s)
             AND EXISTS(SELECT 1 FROM `tabTravel Itinerary` q WHERE q.parent=a.name
                 AND q.parenttype='Travel Request' AND q.parentfield='itinerary' AND q.arrival_date>%s)
           ORDER BY a.name,i.idx LIMIT 10001""" + (" LOCK IN SHARE MODE" if lock else ""),
        (users, companies, end, start), as_dict=True,
    )


def calendar(pairs, start, end, lock=False):
    """Return source intervals only for the requested institution/person pairs."""
    pairs = {(company, person) for company, person in pairs if company and person}
    if not pairs:
        return {}
    start, end = get_datetime(start), get_datetime(end)
    users = tuple(sorted({person for _, person in pairs}))
    companies = tuple(sorted({company for company, _ in pairs}))
    leaves = _leave_rows(start, end, users, companies, lock)
    travel = _travel_rows(start, end, users, companies, lock)
    if len(leaves) > 5000 or len(travel) > 10000:
        frappe.throw("人事可用性来源过多，请缩小人员或日期范围。")
    result = defaultdict(list)

    def add(key, source, name, kind, left, right, uncertain=False):
        if key in pairs and left < end and right > start:
            result[key].append(dict(source=source, name=name, kind=kind,
                                    start=max(start, left), end=min(end, right), uncertain=uncertain))

    for row in leaves:
        first, last = max(getdate(row.from_date), start.date()), min(getdate(row.to_date), end.date())
        if first > last or (row.company, row.user_id) not in pairs:
            continue
        times = None
        if row.half_day and row.half_start is not None and row.half_end is not None:
            try:
                times = partial(row.half_start, row.half_end)
            except (TypeError, ValueError):
                pass
        holidays = set()
        if not row.include_holiday:
            from hrms.utils.holiday_list import get_holiday_dates_between_range
            holidays = {getdate(day) for day in get_holiday_dates_between_range(
                row.employee, str(first), str(last), raise_exception_for_holiday_list=False)}
        half = getdate(row.half_day_date or row.from_date) if row.half_day else None
        for left, right, uncertain in leave_periods(first, last, half, times, holidays):
            add((row.company, row.user_id), LEAVE, row.name, "Rest" if row.is_compensatory else "Leave",
                left, right, uncertain)
    legs = defaultdict(list)
    for row in travel:
        legs[(row.company, row.user_id, row.name)].append((row.departure_date, row.arrival_date))
    for (company, user, name), segments in legs.items():
        known = [(left, right) for left, right in segments if left and right and right > left]
        if known:
            left, right = trip_period(known)
            add((company, user), TRAVEL, name, "Travel", left, right, len(known) != len(segments))
    return result


def effective_shifts(shifts, start, end, sources=None):
    start, end = get_datetime(start), get_datetime(end)
    sources = calendar(((row.company, row.therapist) for row in shifts), start, end) if sources is None else sources
    return [
        frappe._dict(dict(row, starts_at=left, ends_at=right))
        for row in shifts
        for left, right in remaining(max(start, get_datetime(row.starts_at)), min(end, get_datetime(row.ends_at)),
                                     [(r["start"], r["end"]) for r in sources.get((row.company, row.therapist), ())])
    ]


def assert_available(company, person, start, end, lock=False):
    if lock:
        from rehab.staff_project_scope import lock_account
        lock_account(person)
    if calendar([(company, person)], start, end, lock).get((company, person)):
        frappe.throw("该时段与已生效的人事请假、调休或出差重叠，请改期或改派。")
