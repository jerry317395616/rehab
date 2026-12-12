"""Deterministic display layout and conservative reservation counts."""
from datetime import datetime, timedelta

OCCUPIED = {'Scheduled', 'Accepted', 'Completed'}


def as_time(value):
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def minute(value, day):
    return max(0, min(1440, (as_time(value)-as_time(str(day)+' 00:00:00')).total_seconds()/60))


def lanes(rows):
    ends, positions = [], {}
    for row in sorted(rows, key=lambda r: (as_time(r['starts_at']), as_time(r['ends_at']), r['name'])):
        start, end = as_time(row['starts_at']), as_time(row['ends_at'])
        lane = next((i for i, value in enumerate(ends) if value <= start), len(ends))
        if lane == len(ends): ends.append(end)
        else: ends[lane] = end
        positions[row['name']] = lane
    return positions, max(1, len(ends))


def merged_minutes(rows, day):
    periods = sorted((minute(r['starts_at'], day), minute(r['ends_at'], day)) for r in rows)
    merged = []
    for start, end in periods:
        if end <= start: continue
        if merged and start <= merged[-1][1]: merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else: merged.append((start, end))
    return sum(end-start for start, end in merged)


def reservation_count(tasks, sessions, planned):
    """Use the same task/session deduplication as the clinical reservation ledger."""
    result = treatment_progress(tasks, sessions, planned)
    return {key: result[key] for key in ('planned', 'used', 'remaining')}


def _unique(rows):
    indexed = {}
    for row in rows:
        if not row.get('name') or row['name'] in indexed:
            raise ValueError('任务或治疗记录编号缺失或重复，剩余次数须核对。')
        indexed[row['name']] = row
    return indexed


def treatment_progress(tasks, sessions, planned):
    """Count each task or standalone session once, including legacy one-way references."""
    tasks = _unique(r for r in tasks if r['status'] in OCCUPIED)
    sessions = _unique(r for r in sessions if r['docstatus'] != 2)
    by_task = {}
    for row in sessions.values():
        if row['docstatus'] not in (0, 1):
            raise ValueError('治疗记录状态异常，剩余次数须核对。')
        name = row.get('rehab_treatment_task')
        if name:
            if name in by_task: raise ValueError('同一任务有多份未撤销治疗记录，剩余次数须核对。')
            by_task[name] = row
    used_sessions = set()
    reserved = 0
    for name, task in tasks.items():
        pointer = task.get('therapy_session')
        session = by_task.get(name) or sessions.get(pointer)
        if session:
            if ((pointer and pointer != session['name'])
                    or (session.get('rehab_treatment_task') and session['rehab_treatment_task'] != name)
                    or session['name'] in used_sessions):
                raise ValueError('任务与治疗记录的关联冲突，剩余次数须核对。')
            used_sessions.add(session['name'])
        if task['status'] == 'Completed' and (not session or session['docstatus'] != 1):
            raise ValueError('已完成任务缺少有效提交的治疗记录，剩余次数须核对。')
        if task['status'] != 'Completed':
            reserved += 1
    standalone = sessions.keys() - used_sessions
    reserved += sum(sessions[name]['docstatus'] == 0 for name in standalone)
    used = len(tasks) + len(standalone)
    return dict(planned=int(planned), used=used, remaining=max(0, int(planned)-used),
                reserved=reserved, completed=used-reserved)
