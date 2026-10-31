"""Interpret only explicit, valid hospital-local vital observation times."""
from rehab.quality_event_rules import session_time


def measurement_time(day, clock):
    try:
        return session_time(day, clock)
    except (TypeError, ValueError, OverflowError):
        return None
