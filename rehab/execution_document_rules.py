"""Frozen execution text; physical completion never proves a verified signature."""
from rehab.execution_history_rules import run_period, instant
from rehab.execution_rules import end_values
from rehab.execution_draft_rules import template_snapshot
from rehab.onsite_rules import digest
from rehab.consent_rules import capture

SCHEMA = 'rehab-execution-document-v1'
EXECUTION_FIELDS = ('name', 'treatment_task', 'patient', 'company', 'rehab_order',
    'episode', 'encounter_key', 'actual_location', 'actual_start', 'actual_end',
    'recorded_at', 'ended_recorded_at', 'end_time_source', 'end_entry_reason',
    'amount', 'unit', 'result', 'reaction')


def binding_state(active_count, legacy, chosen, document):
    """Absence, denied access and stale content are different read outcomes."""
    if active_count > 1 or active_count and legacy:
        return 'Ambiguous'
    if legacy:
        return 'Legacy'
    if chosen and not document:
        return 'Restricted'
    if document:
        if not document.get('fresh'):
            return 'Stale'
        return document.get('status') or 'Restricted'
    return 'Missing'


def execution_source(task, run, observations, now):
    period = run_period(task, run, now)
    if period['open'] or period['interrupted']:
        raise ValueError('待签执行文书须绑定已登记正常结束的原执行；中断须另行交接。')
    end_values(run.get('amount'), run.get('unit'), run.get('result'), run.get('reaction'), False)
    if not run.get('actual_location') or not run.get('ended_recorded_at'):
        raise ValueError('原执行缺少真实地点或结束登记时间，请核对。')
    if instant(run.get('ended_recorded_at')) < period['actual_end']:
        raise ValueError('结束登记时间不能早于实际结束。')
    rows = []
    seen = set()
    for row in observations:
        if (not row.get('name') or row.get('name') in seen or not row.get('content')
                or row.get('execution') != run.get('name') or row.get('actor') != run.get('actor')
                or any(row.get(k) != run.get(k) for k in ('treatment_task', 'patient', 'company', 'rehab_order', 'episode', 'encounter_key'))
                or not period['actual_start'] <= instant(row.get('observed_at')) <= instant(now)):
            raise ValueError('过程观察与原执行来源不一致。')
        seen.add(row['name'])
        rows.append({k: str(row.get(k) or '') for k in ('name', 'content', 'observed_at')})
    rows.sort(key=lambda r: (r['observed_at'], r['name']))
    execution = {k: str(run.get(k)) if run.get(k) is not None else '' for k in EXECUTION_FIELDS}
    if run.get('medical_template_snapshot'):
        execution['medical_template_snapshot'] = template_snapshot(run.get('medical_template_snapshot'))
    return dict(doctype='Rehab Treatment Execution', name=run.get('name'), schema=SCHEMA,
        patient=task.get('patient'), company=task.get('company'), therapy_type=task.get('therapy_type'),
        rehab_order=task.get('rehab_order'), treatment_task=task.get('name'),
        episode=run.get('episode'), encounter_key=run.get('encounter_key'),
        execution=execution, observations=rows)


def capture_rows(case, snapshot, captures):
    """Validate retained party receipts without treating an image/flag as CA proof."""
    if digest(snapshot) != case.get('snapshot_digest'):
        raise ValueError('文书内容摘要不一致，请核对原版本。')
    people = snapshot.get('participants') or {}
    seen = set()
    result = []
    for row in captures:
        party = row.get('party')
        person = people.get(party) or {}
        value = row.get('capture') or {}
        normalized = capture(value, person.get('name'))
        if (party not in people or party in seen or row.get('consent_case') != case.get('name')
                or row.get('snapshot_digest') != case.get('snapshot_digest')
                or row.get('actor') != person.get('user') or row.get('actor_name') != person.get('name')
                or normalized != value or digest(value) != row.get('capture_digest') or value.get('typed_name') != person.get('name')
                or value.get('decision') not in ('Confirm', 'Decline') or row.get('signature_verified')):
            raise ValueError('签署采集与本人、文书版本或验证来源不一致。')
        seen.add(party)
        result.append(dict(party=party, name=person['name'], captured_at=row.get('captured_at'),
            decision=value['decision'], method=value.get('method'), verified=False))
    if case.get('status') == 'Collected' and (seen != set(people) or any(r['decision'] != 'Confirm' for r in result)):
        raise ValueError('已收齐状态与各方本人采集回执不一致。')
    return result
