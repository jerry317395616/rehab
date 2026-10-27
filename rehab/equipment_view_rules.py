"""Small presentation rules for authorized equipment work queues."""
from datetime import date


def inspection_state(dates, today):
    dates = [date.fromisoformat(str(value)[:10]) for value in dates if value]
    if not dates:
        return 'none'
    earliest = min(dates)
    return 'overdue' if earliest < today else 'today' if earliest == today else 'future'


def matches_view(row, view, user):
    if view == 'all':
        return True
    if view == 'mine':
        return any(p['assigned_to'] == user and p['state'] in ('today', 'overdue') for p in row['plans'])
    if view in ('today', 'overdue'):
        return any(p['state'] == view for p in row['plans'])
    if view == 'holds':
        return row['open_holds'] > 0
    if view == 'review':
        return row['review_holds'] > 0
    return False
