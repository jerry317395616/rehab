"""Deterministic quality definitions and independent workflow decisions."""
from datetime import datetime

RULE_TYPES = {'assessment_timeliness', 'order_execution', 'tcm_node', 'document_completeness', 'risk_verification'}

def text(value, label, required=True, maximum=4000):
    value = str(value or '').strip()
    if required and not value: raise ValueError(label + '不能为空。')
    if len(value) > maximum: raise ValueError(label + '过长。')
    return value

def definition(data):
    kind = data.get('rule_type')
    if kind not in RULE_TYPES: raise ValueError('请选择支持的检查类型。')
    result = {key: text(data.get(key), label) for key, label in (
        ('rule_code','规则编码'),('numerator','分子口径'),('denominator','分母口径'),
        ('exclusions','排除条件'),('deduplication','去重口径'),('responsible','责任人'))}
    basis = data.get('time_basis')
    if basis not in ('due_date','actual','recorded'): raise ValueError('时间口径无效。')
    hours = float(data.get('threshold_hours') or 0)
    if not 0 <= hours <= 8760: raise ValueError('时限须为0至8760小时。')
    warning = data.get('warning') or {}
    if warning.get('mode') not in ('提示','阻断','升级'): raise ValueError('请选择预警动作。')
    if warning.get('channel') != '站内通知': raise ValueError('当前仅支持站内通知渠道。')
    recipient = text(warning.get('recipient'), '预警责任人')
    threshold = float(warning.get('threshold') or 0)
    dedupe = float(warning.get('dedupe_hours') or 0)
    if not 0 <= threshold <= 100 or not 0 < dedupe <= 8760: raise ValueError('阈值须为0至100，去重小时数须大于0。')
    result.update(rule_type=kind,time_basis=basis,threshold_hours=hours,department=data.get('department') or '',
        warning=dict(mode=warning['mode'],channel='站内通知',recipient=recipient,threshold=threshold,dedupe_hours=dedupe))
    return result

def independent(author, responsible, reviewer, actor, state, expected='Pending Review'):
    if state != expected or actor != reviewer or actor in (author, responsible):
        raise ValueError('须由指定的独立复核人本人办理当前待复核版本。')

def ratio(rows):
    included = [r for r in rows if r.get('included') and not r.get('unavailable')]
    numerator = sum(bool(r.get('numerator')) for r in included)
    return dict(numerator=numerator,denominator=len(included),excluded=sum(not r.get('included') for r in rows),
        rate=round(numerator / len(included) * 100, 4) if included else None)

def confirm(value):
    if value is not True and value != 1: raise ValueError('请本人主动勾选核对确认。')

def source_versions_match(evidence, current):
    return all(not e.get('digest') or e['digest'] == current[(e['doctype'],e['name'])]['digest'] for e in evidence)
