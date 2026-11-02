"""Pure matching rules for overlapping treatment holds.

An absent encounter or practitioner is unknown, never proof that a hold does
not apply. This is deliberately independent from the clinical order state.
"""
from contextlib import contextmanager
from contextvars import ContextVar

HOLD = 'Rehab Treatment Hold'
_operation = ContextVar('rehab_treatment_hold_operation', default=None)


@contextmanager
def hold_operation(action):
    token = _operation.set(action)
    try:
        yield
    finally:
        _operation.reset(token)


def operation():
    return _operation.get()


def order_encounter(order):
    ip, pe = order.get('inpatient_record'), order.get('patient_encounter')
    setting = order.get('care_setting')
    if ip and not pe and setting in ('Inpatient', 'Bedside'):
        return 'ip:' + ip
    if pe and not ip and setting == 'Outpatient':
        return 'pe:' + pe
    return None


def applies(hold, order, therapist=None, task=None):
    if hold.get('status') not in ('Active', 'Stopped'):
        return False
    if hold.get('patient') != order.get('patient') or hold.get('company') != order.get('company'):
        return False
    encounter = order_encounter(order)
    # Old orders without a verified encounter must be checked, not assumed
    # unrelated. A known, different encounter is outside this hold.
    if encounter and hold.get('encounter_key') != encounter:
        return False
    if hold.get('rehab_order') and hold.get('rehab_order') != order.get('name'):
        return False
    if hold.get('treatment_task') and hold.get('treatment_task') != task:
        # A task-specific hold cannot be safely excluded from an execution
        # that has not supplied a task identity.
        if task:
            return False
    if hold.get('therapist') and therapist and hold.get('therapist') != therapist:
        return False
    return True


def requires_replan(hold, order, therapist, task, scheduled_end):
    """A hold spanning the scheduled end does not restore an expired slot."""
    if hold.get('status') != 'Resumed' or not hold.get('paused_at') or not hold.get('resumed_at'):
        return False
    if not applies({**hold, 'status': 'Active'}, order, therapist, task):
        return False
    return hold['paused_at'] < scheduled_end <= hold['resumed_at']


def overlaps_hold(hold, order, therapist, task, start, end):
    """Treat the actual interval and pause as half-open time ranges."""
    if hold.get('status') not in ('Active', 'Resumed', 'Stopped') or not hold.get('paused_at'):
        return False
    if not applies({**hold, 'status': 'Active'}, order, therapist, task):
        return False
    return end > hold['paused_at'] and (not hold.get('resumed_at') or start < hold['resumed_at'])
