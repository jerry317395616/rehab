"""Presentation rules preserve frozen field identities and distinguish missing data."""
from datetime import datetime

PRECHECK_LABELS={'操作前患者状态与风险核对','操作前风险与状态核对','操作前风险核对'}


def field_sections(fields):
    return {'precheck':[f['key'] for f in fields if f['label'] in PRECHECK_LABELS],
            'procedure':[f['key'] for f in fields if f['label'] not in PRECHECK_LABELS]}


def record_state(records,complete_scope=True):
    active=[r for r in records if r['status'] in ('Draft','Submitted')]
    if not complete_scope or len(active)>1:return 'unknown'
    if not active:return 'empty'
    row=active[0]
    if row['status']=='Submitted':return 'archived' if row['docstatus']==1 else 'unknown'
    return 'draft' if row['docstatus']==0 else 'unknown'


def actual_minutes(start,end):
    if not start or not end:return None
    try:value=(datetime.fromisoformat(str(end))-datetime.fromisoformat(str(start))).total_seconds()/60
    except (ValueError,TypeError):return None
    return round(value,2) if value>0 else None


def missing_fields(schema,answers,actual_start,actual_end,outcome,adverse_event,adverse_notes):
    result=[f['key'] for f in schema['fields'] if f.get('required') and (answers.get(f['key']) is None or answers.get(f['key'])=='' or answers.get(f['key'])==[])]
    for key,value in (('actual_start',actual_start),('actual_end',actual_end),('outcome',(outcome or '').strip())):
        if not value:result.append(key)
    if adverse_event not in ('No','Yes'):result.append('adverse_event')
    if adverse_event=='Yes' and not (adverse_notes or '').strip():result.append('adverse_notes')
    return result
