"""Frozen evidence navigation; an audit read never authorizes an action."""
from rehab.patient_portal_rules import canonical,digest

ACCESS='Rehab Insurance Audit Access'
SECTIONS=('overview','intent','routing','policy','catalog','rules','exclusions','findings','current','history','sources','coverage','qualifications','acknowledgements','uses','reads')


def audit_consent(value):
    if value is not True:raise ValueError('须由实际审计人员明确确认本次用途并留痕。')
    return True


def verify_check(header,value):
    from rehab.insurance_action_rules import fingerprint
    expected=(value['company'],value['patient'],value['actor'],value['stage'],value['result']['status'],value['control']['name'],value['intent']['doctype'],value['intent']['name'])
    keys=('company','patient','actor','stage','status','control','source_type','source_name')
    if value['schema']!='rehab-insurance-action-v1' or tuple(header.get(k) for k in keys)!=expected or canonical(value)!=header.get('payload_json') or digest(value)!=header.get('payload_digest') or fingerprint(value)!=header.get('fingerprint'):
        raise ValueError('原实时核验回执身份、冻结内容或摘要不一致。')
    if value['result'].get('clinical_execution_authorized') or value['result'].get('billing_authorized'):
        raise ValueError('核验结果不能包含诊疗或计费授权。')


def intents(value):
    root=value['intent'];result=list(root.get('batch') or [root])
    for item in list(result):
        for key in ('completion_target','nursing_completion'):
            if item.get(key):result.append(item[key])
    return result


def section_rows(value,section):
    if section not in SECTIONS:raise ValueError('请选择受保护的审计证据分区。')
    if section=='intent':return intents(value)
    if section=='routing':return [dict(kind='control',value=value['control']),*[dict(kind='route',value=x) for x in value['routes']],*[dict(kind='policy',value=x) for x in value['policies']],*([dict(kind='clinical_dependencies',value=value['clinical_dependencies'])] if value.get('clinical_dependencies') else [])]
    policy=value.get('policy_content') or {}
    if section=='policy':return [{k:v for k,v in policy.items() if k not in ('catalog','rules','excluded_items')}] if policy else []
    if section in ('catalog','rules','exclusions'):return policy.get('excluded_items' if section=='exclusions' else section,[])
    if section=='findings':return value['result']['findings']
    if section in ('current','history'):return (value.get('facts') or {}).get(section,[])
    if section=='sources':return [dict(doctype=dt,record=row) for dt,rows in sorted((value.get('evidence') or {}).get('records',{}).items()) for row in rows]
    if section=='coverage':return [dict(kind='membership',value=(value.get('evidence') or {}).get('membership',{})),dict(kind='facts_scope',value={k:v for k,v in (value.get('facts') or {}).items() if k not in ('current','history')}),dict(kind='resolved_exclusions',value=value.get('resolved_exclusions',[])),dict(kind='unresolved_issues',value=value.get('unresolved_issues',[])),dict(kind='clinical_source',value=value.get('clinical_source')),*([dict(kind='batch_context',value=value['batch_context'])] if value.get('batch_context') else [])]
    if section=='qualifications':return value.get('qualifications',[])
    return []
