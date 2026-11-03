"""Project already-authorized outpatient sources without guessing visit links."""
from datetime import datetime, timedelta
import math

APPOINTMENT_STATUSES = {'Scheduled', 'Open', 'Confirmed', 'Checked In', 'Checked Out', 'Closed'}
ENCOUNTER_STATUSES = {'Open', 'Ordered', 'Completed'}


def eligible(row, kind, day):
    field = 'encounter_date' if kind == 'encounter' else 'appointment_date'
    statuses = ENCOUNTER_STATUSES if kind == 'encounter' else APPOINTMENT_STATUSES
    return bool(str(row.get(field) or '') == day and row.get('status') in statuses
        and not row.get('inpatient_record') and not row.get('emergency_record')
        and int(row.get('docstatus') or 0) != 2)


def compose(encounters, appointments, day):
    """Only an explicit native appointment link can combine two visible rows."""
    appointments = {r['name']: r for r in appointments if eligible(r, 'appointment', day)}
    linked = set()
    rows = []
    for visit in encounters:
        if not eligible(visit, 'encounter', day):
            continue
        appointment = appointments.get(visit.get('appointment'))
        if appointment and any(appointment.get(k) != visit.get(k) for k in ('patient', 'company')):
            appointment = None
        if appointment:
            linked.add(appointment['name'])
        rows.append(dict(patient=visit['patient'], company=visit['company'],
            department=visit.get('medical_department'), encounter=visit['name'],
            appointment=appointment['name'] if appointment else None, source_key='pe:' + visit['name']))
    for appointment in appointments.values():
        if appointment['name'] not in linked:
            rows.append(dict(patient=appointment['patient'], company=appointment['company'],
                department=appointment.get('department'), encounter=None,
                appointment=appointment['name'], source_key='ap:' + appointment['name']))
    return rows


def checkin(status):
    labels = {'Checked In': '已签到', 'Checked Out': '已签退', 'Closed': '已关闭（签到待核实）',
              'Scheduled': '未签到', 'Open': '未签到', 'Confirmed': '未签到'}
    group = 'Checked In' if status in ('Checked In', 'Checked Out') else 'Not Checked In' if status in ('Scheduled', 'Open', 'Confirmed') else ''
    return dict(label=labels.get(status, '无预约签到记录'), group=group)


def appointment_slot(row):
    if row.get('appointment_based_on_check_in'):
        return dict(state='queue', label='排队预约 · 时段待定', starts_at=None, ends_at=None)
    try:
        if row.get('appointment_time') in (None, ''):
            raise ValueError()
        minutes = float(row.get('duration') or 0)
        if not math.isfinite(minutes) or minutes <= 0:
            raise ValueError()
        clock = str(row['appointment_time'])
        if len(clock.split(':')[0]) == 1 and clock.split(':')[0].isdigit():clock = '0' + clock
        start = datetime.fromisoformat(str(row['appointment_date']) + ' ' + clock)
        end = start + timedelta(minutes=minutes)
        label = start.strftime('%H:%M') + '–' + (end.strftime('%m-%d %H:%M') if start.date() != end.date() else end.strftime('%H:%M'))
        return dict(state='timed', label=label, starts_at=str(start), ends_at=str(end))
    except (KeyError, ValueError, TypeError, OverflowError):
        return dict(state='unknown', label='预约时段待核对', starts_at=None, ends_at=None)
