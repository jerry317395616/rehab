"""Nursing presentation states distinguish checks from actual care completion."""
def task_state(task, records, complete_scope=True):
    active=[r for r in records if r['status'] in ('Draft','Submitted')]
    if not complete_scope or len(active)>1 or any(r.get('docstatus')!=(1 if r['status']=='Submitted' else 0) for r in active):return 'unknown'
    record=active[0] if active else None;status=task.get('status')
    if status=='Completed':
        return 'completed' if task.get('requires_execution') and record and record['status']=='Submitted' and task.get('completed_by')==record.get('recorded_by') and str(task.get('completed_at') or '')==str(record.get('actual_end') or '') and task.get('completed_at') else 'unknown'
    if status in ('Cancelled','Not Completed'):return 'unknown' if record else 'cancelled' if status=='Cancelled' else 'not_completed'
    if status=='Assigned':return 'unknown' if record else 'verify'
    checked=bool(task.get('checked_at'));flags=[task.get(k) for k in ('identity_checked','project_checked','frequency_checked')]
    if status=='Mismatch':return 'mismatch' if checked and not all(flags) and not record else 'unknown'
    if status!='Verified' or not checked or not all(flags):return 'unknown'
    if not task.get('requires_execution'):return 'unknown' if record else 'checked'
    if record:return 'draft' if record['status']=='Draft' else 'unknown'
    return 'execution'


def check_result(values, checked_at):
    if not checked_at:return '待明确核对'
    return '核对一致' if all(values) else '核对不符'
