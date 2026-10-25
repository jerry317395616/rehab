"""Only Rehab-owned tables and provenance fields; native role grants stay intact."""
from pathlib import Path
import json
ROOT = Path(__file__).resolve().parents[1] / 'rehab/rehab/doctype'
ROLES = ('Rehab Manager', 'Rehab Physician', 'Rehab Therapist', 'Rehab Nurse', 'Rehab Clinical Reviewer', 'Rehab Auditor')


def f(name, label, kind='Data', options=None, **extra):
    return dict(fieldname=name, label=label, fieldtype=kind, read_only=1, **({'options': options} if options else {}), **extra)


def write(name, fields):
    slug = name.lower().replace(' ', '_'); root = ROOT / slug; root.mkdir(exist_ok=True); (root / '__init__.py').touch()
    (root / (slug + '.py')).write_text('from rehab.protocol_models import ProtocolDocument\n\nclass ' + name.replace(' ', '') + '(ProtocolDocument):\n    pass\n', encoding='utf-8')
    for field in fields:
        if field['fieldname'] in ('company', 'family', 'status', 'kind', 'protocol', 'patient', 'actor', 'category', 'impairment'):
            field['search_index'] = 1
    data = dict(doctype='DocType', name=name, module='Rehab', custom=0, engine='InnoDB', track_changes=1, allow_rename=0,
                autoname='hash', sort_field='modified', sort_order='DESC', field_order=[r['fieldname'] for r in fields], fields=fields,
                permissions=[dict(role=role, read=1, select=1) for role in ROLES])
    (root / (slug + '.json')).write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


write('Rehab Protocol', [
    f('title', '方案或组套名称', reqd=1, length=200, in_list_view=1), f('kind', '用途', 'Select', 'Recommendation\nOrder Set', reqd=1, in_list_view=1),
    f('company', '机构', 'Link', 'Company', reqd=1), f('family', '方案系列', reqd=1), f('version', '版本', 'Int', reqd=1),
    f('version_key', '版本唯一键', unique=1, hidden=1), f('status', '状态', 'Select', 'Draft\nIn Review\nPublished\nSuperseded\nWithdrawn\nDeleted', in_list_view=1),
    f('category', '类型', reqd=1), f('impairment', '功能障碍', reqd=1), f('review_due_on', '复审日期', 'Date', reqd=1),
    f('content_json', '方案内容', 'Code', 'JSON', reqd=1, hidden=1), f('content_digest', '内容摘要', hidden=1),
    f('created_by', '本版作者', 'Link', 'User', reqd=1), f('last_edited_by', '最近编辑人', 'Link', 'User', reqd=1),
    f('reviewer', '指定临床审核人', 'Link', 'User'), f('reviewed_by', '审核人', 'Link', 'User'),
    f('reviewed_at', '审核时间', 'Datetime'), f('review_note', '审核或移除说明', 'Small Text'),
    f('active_key', '当前发布唯一键', unique=1, hidden=1), f('request_key', '建立请求键', unique=1, hidden=1), f('request_payload_digest', '请求摘要', hidden=1)])
write('Rehab Protocol Use', [
    f('protocol', '方案版本', 'Link', 'Rehab Protocol', reqd=1), f('patient', '患者', 'Link', 'Patient', reqd=1),
    f('company', '机构', 'Link', 'Company', reqd=1), f('source_assessment', '来源评估', 'Link', 'Rehab Assessment Task'),
    f('actor', '分派人', 'Link', 'User', reqd=1), f('status', '状态', 'Select', 'Building\nApplied', reqd=1),
    f('content_digest', '采用方案摘要', reqd=1), f('input_json', '已确认内容与来源快照', 'Code', 'JSON', reqd=1, hidden=1, permlevel=1),
    f('result_json', '实际生成单据', 'Code', 'JSON', hidden=1, permlevel=1), f('request_key', '分派请求键', unique=1, hidden=1), f('request_payload_digest', '分派请求摘要', hidden=1)])
write('Rehab Protocol Event', [
    f('protocol', '方案版本', 'Link', 'Rehab Protocol', reqd=1), f('actor', '操作人', 'Link', 'User', reqd=1),
    f('action', '操作', reqd=1), f('event_time', '时间', 'Datetime', reqd=1), f('reason', '说明', 'Small Text'),
    f('content_digest', '当时内容摘要', hidden=1)])
path = ROOT / 'rehab_order/rehab_order.json'; order = json.loads(path.read_text(encoding='utf-8'))
for field in [f('protocol_use', '方案与组套来源', 'Link', 'Rehab Protocol Use', no_copy=1),
              f('protocol_item_key', '来源项目标识', no_copy=1, hidden=1),
              f('protocol_defaults_json', '已审核方案默认约束', 'Code', 'JSON', no_copy=1, hidden=1)]:
    if field['fieldname'] not in order['field_order']:
        order['field_order'].append(field['fieldname']); order['fields'].append(field)
path.write_text(json.dumps(order, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
