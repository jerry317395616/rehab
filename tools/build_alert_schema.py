"""Rehab-owned operational alert tables; no native permission or schema changes."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1] / 'rehab/rehab/doctype'
ROLES = ('Rehab Manager', 'Rehab Physician', 'Rehab Therapist', 'Rehab Nurse', 'Rehab Clinical Reviewer', 'Rehab Auditor')


def f(name, label, kind='Data', options=None, **extra):
    return dict(fieldname=name, label=label, fieldtype=kind, read_only=1, **({'options': options} if options else {}), **extra)


def write(name, fields):
    slug = name.lower().replace(' ', '_'); root = ROOT / slug; root.mkdir(exist_ok=True)
    (root / '__init__.py').touch()
    (root / (slug + '.py')).write_text(f'from rehab.alert_models import AlertDocument\n\nclass {name.replace(" ", "")}(AlertDocument):\n    pass\n', encoding='utf-8')
    for field in fields:
        if field['fieldname'] in ('patient', 'company', 'source_name', 'recipient', 'status', 'family', 'rule', 'alert', 'last_scan_at'):
            field['search_index'] = 1
    data = dict(doctype='DocType', name=name, module='Rehab', custom=0, engine='InnoDB', track_changes=1, allow_rename=0, autoname='hash',
                sort_field='modified', sort_order='DESC', field_order=[r['fieldname'] for r in fields], fields=fields,
                permissions=[dict(role=role, read=1, select=1) for role in ROLES])
    (root / (slug + '.json')).write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


write('Rehab Alert Rule', [f('title', '规则名称', reqd=1, in_list_view=1), f('company', '机构', 'Link', 'Company', reqd=1),
    f('family', '规则系列', reqd=1), f('version', '版本', 'Int', reqd=1), f('version_key', '规则版本键', unique=1, hidden=1),
    f('kind', '预警场景', reqd=1), f('status', '状态', 'Select', 'Draft\nEnabled\nDisabled', in_list_view=1),
    f('rule_json', '冻结规则', 'Code', 'JSON', hidden=1, reqd=1), f('rule_digest', '规则摘要', hidden=1),
    f('created_by', '规则责任人', 'Link', 'User', reqd=1), f('changed_by', '启停操作人', 'Link', 'User'),
    f('changed_at', '启停时间', 'Datetime'), f('change_reason', '启停说明', 'Small Text'),
    f('last_scan_at', '最后扫描时间', 'Datetime'), f('scan_cursor', '来源扫描游标', hidden=1), f('reconcile_cursor', '历史核对游标', hidden=1),
    f('last_scan_count', '本批检查来源数', 'Int'), f('last_scan_error', '最近扫描问题'),
    f('request_key', '建立请求键', unique=1, hidden=1), f('request_payload_digest', '建立请求摘要', hidden=1)])

write('Rehab Alert', [f('rule', '触发规则版本', 'Link', 'Rehab Alert Rule', reqd=1), f('family', '规则系列', reqd=1),
    f('kind', '预警场景', reqd=1), f('company', '机构', 'Link', 'Company', reqd=1), f('patient', '患者', 'Link', 'Patient', reqd=1),
    f('department', '科室', 'Link', 'Medical Department'), f('source_doctype', '来源类型', 'Link', 'DocType', reqd=1),
    f('source_name', '来源单据', 'Dynamic Link', 'source_doctype', reqd=1), f('recipient', '接收人', 'Link', 'User', reqd=1),
    f('priority', '优先级', 'Select', 'Normal\nUrgent'), f('status', '状态', 'Select', 'Open\nAcknowledged\nResolved\nSource Cleared', in_list_view=1),
    f('detected_at', '检测时间', 'Datetime', reqd=1, in_list_view=1), f('facts_json', '触发时事实', 'Code', 'JSON', hidden=1),
    f('rule_snapshot', '触发规则快照', 'Code', 'JSON', hidden=1), f('rule_digest', '规则摘要', hidden=1), f('active_key', '活动事件唯一键', unique=1, hidden=1),
    f('in_app_status', '站内状态', 'Select', 'Created'), f('acknowledged_by', '确认人', 'Link', 'User'), f('acknowledged_at', '确认时间', 'Datetime'),
    f('resolved_by', '处理人', 'Link', 'User'), f('resolved_at', '处理时间', 'Datetime'), f('resolution_note', '处理说明', 'Small Text'),
    f('cleared_at', '规则不再匹配时间', 'Datetime')])

write('Rehab Alert Event', [f('alert', '预警', 'Link', 'Rehab Alert', reqd=1), f('action', '操作', reqd=1, in_list_view=1),
    f('actor', '操作人', 'Link', 'User', reqd=1), f('event_time', '时间', 'Datetime', reqd=1), f('note', '说明', 'Small Text'),
    f('before_status', '原状态'), f('after_status', '新状态')])
