"""One explicitly verified event, without clinical or billing inference."""

ACTIVE_APPOINTMENTS = frozenset(('Scheduled', 'Open', 'Confirmed', 'Checked In'))
CLOSED_APPOINTMENTS = frozenset(('Closed', 'Checked Out'))
LIVE_TASKS = frozenset(('Scheduled', 'Accepted', 'Completed'))


def same_event(task, appointment, practitioner_user, period):
    """Both sides must identify the same patient, provider, unit and exact interval."""
    if not task or not appointment or not period or len(period) != 2:
        return False
    start, end = period
    return bool(
        task.get('native_appointment') and task.get('native_appointment') == appointment.get('name')
        and task.get('native_appointment_unit') and task.get('native_appointment_unit') == appointment.get('service_unit')
        and task.get('patient') and task.get('patient') == appointment.get('patient')
        and task.get('company') and task.get('company') == appointment.get('company')
        and task.get('assigned_to') and task.get('assigned_to') == practitioner_user
        and not appointment.get('appointment_based_on_check_in')
        and appointment.get('docstatus', 0) != 2
        and start and end and start < end
        and task.get('starts_at') == start and task.get('ends_at') == end
    )


def acceptable_status(task_status, appointment_status):
    if task_status in ('Scheduled', 'Accepted'):
        return appointment_status in ACTIVE_APPOINTMENTS
    if task_status == 'Completed':
        return appointment_status in ACTIVE_APPOINTMENTS | CLOSED_APPOINTMENTS
    return False


def deduplicable(task, appointment, practitioner_user, period):
    return (task.get('status') in LIVE_TASKS and appointment.get('status') in ACTIVE_APPOINTMENTS
            and same_event(task, appointment, practitioner_user, period))
