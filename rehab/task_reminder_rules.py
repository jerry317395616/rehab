"""Non-sensitive change hints for the current assignee's task inbox."""

FIELDS = {
    'Rehab Assessment Task': ('assigned_to', 'assigned_role', 'status', 'docstatus', 'due_date'),
    'Rehab Treatment Task': ('assigned_to', 'status', 'docstatus', 'starts_at', 'ends_at'),
    'Rehab Nursing Task': ('assigned_to', 'status', 'docstatus', 'due_at', 'requires_execution'),
    'Rehab Followup Task': ('assigned_to', 'assigned_role', 'status', 'docstatus', 'due_on'),
    'Rehab Screening Case': ('recipient', 'status'),
}


def fingerprint(doctype, value):
    if doctype not in FIELDS:
        raise ValueError('Unsupported task type')
    if value is None:
        return None
    return tuple(str(value.get(k) if value.get(k) is not None else '') for k in FIELDS[doctype])


def recipients(before, after):
    """Only assignees, never patient or task details, appear in a hint."""
    if before == after or after is None:
        return ()
    return tuple(sorted({v[0] for v in (before, after) if v and v[0] and v[0] != 'Guest'}))
