"""Generate Rehab-owned follow-up tables. No native fields or permissions change."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1] / 'rehab/rehab/doctype'
ROLES = ('Rehab Manager', 'Rehab Physician', 'Rehab Therapist', 'Rehab Nurse', 'Rehab Clinical Reviewer', 'Rehab Auditor')


def f(name, label, kind='Data', options=None, **extra):
    return dict(fieldname=name, label=label, fieldtype=kind, read_only=1, **({'options': options} if options else {}), **extra)


def write(name, fields):
    slug = name.lower().replace(' ', '_'); root = ROOT / slug; root.mkdir(exist_ok=True)
    (root / '__init__.py').touch()
    (root / (slug + '.py')).write_text(f'from rehab.followup_models import FollowupDocument\n\nclass {name.replace(" ", "")}(FollowupDocument):\n    pass\n', encoding='utf-8')
    for field in fields:
        if field['fieldname'] in ('patient', 'company', 'inpatient_record', 'followup_plan', 'followup_task', 'assigned_to', 'status', 'due_on'):
            field['search_index'] = 1
    data = dict(doctype='DocType', name=name, module='Rehab', custom=0, engine='InnoDB', track_changes=1, allow_rename=0, autoname='hash',
                sort_field='modified', sort_order='DESC', field_order=[r['fieldname'] for r in fields], fields=fields,
                permissions=[dict(role=role, read=1, select=1) for role in ROLES])
    (root / (slug + '.json')).write_text(json.dumps(data, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


write('Rehab Followup Template', [f('title', '模板名称', reqd=1, in_list_view=1), f('company', '机构', 'Link', 'Company', reqd=1),
    f('followup_type', '随访类型', reqd=1), f('family', '模板系列', reqd=1), f('version', '版本', 'Int', reqd=1, in_list_view=1),
    f('version_key', '版本唯一键', unique=1, hidden=1), f('status', '状态', 'Select', 'Draft\nPublished\nRetired', in_list_view=1),
    f('rules_json', '随访规则及内容', 'Code', 'JSON', hidden=1, reqd=1), f('rules_digest', '内容摘要', hidden=1), f('reference', '内容及随访规则依据', 'Small Text'),
    f('created_by', '建立人', 'Link', 'User'), f('reviewed_by', '临床审核人', 'Link', 'User'), f('reviewed_at', '审核时间', 'Datetime'), f('review_note', '审核说明', 'Small Text'),
    f('retired_by', '停用人', 'Link', 'User'), f('retired_at', '停用时间', 'Datetime'), f('retirement_reason', '停用原因', 'Small Text'),
    f('request_key', '建立请求键', unique=1, hidden=1), f('request_payload_digest', '建立请求摘要', hidden=1)])

identity = [f('patient', '患者', 'Link', 'Patient', reqd=1), f('patient_name', '患者姓名', in_list_view=1), f('company', '机构', 'Link', 'Company', reqd=1),
    f('department', '出院科室', 'Link', 'Medical Department'), f('inpatient_record', '原生住院记录', 'Link', 'Inpatient Record', reqd=1),
    f('admitted_at', '原生入院时间', 'Datetime'), f('discharged_at', '原生出院时间', 'Datetime', reqd=1)]
write('Rehab Followup Plan', [*identity, f('title', '随访计划', reqd=1, in_list_view=1), f('followup_type', '随访类型', reqd=1),
    f('status', '状态', 'Select', 'Draft\nActive\nClosed\nTerminated', in_list_view=1), f('starts_on', '随访起始日', 'Date', reqd=1),
    f('assigned_to', '默认随访责任人', 'Link', 'User', reqd=1), f('assigned_role', '执行角色', reqd=1), f('created_by', '制定人', 'Link', 'User', reqd=1),
    f('source_snapshot', '出院来源快照', 'Code', 'JSON', hidden=1), f('source_digest', '来源摘要', hidden=1),
    f('revision', '当前规则版本', 'Int'), f('policy_json', '当前计划规则', 'Code', 'JSON', hidden=1), f('policy_digest', '规则摘要', hidden=1),
    f('contact_basis', '联系依据及授权记录', 'Small Text'), f('contact_allowed', '已核对允许联系', 'Check'), f('contact_withdrawn_at', '停止联系时间', 'Datetime'),
    f('activated_by', '临床确认人', 'Link', 'User'), f('activated_at', '启用时间', 'Datetime'), f('activation_note', '临床确认说明', 'Small Text'),
    f('closed_by', '关闭人', 'Link', 'User'), f('closed_at', '关闭时间', 'Datetime'), f('close_reason', '总结或终止原因', 'Small Text'),
    f('episode_key', '未关闭计划唯一键', unique=1, hidden=1), f('request_key', '建立请求键', unique=1, hidden=1), f('request_payload_digest', '建立请求摘要', hidden=1)])

write('Rehab Followup Revision', [f('followup_plan', '随访计划', 'Link', 'Rehab Followup Plan', reqd=1), f('revision', '版本', 'Int', reqd=1),
    f('revision_key', '版本唯一键', unique=1, hidden=1), f('policy_json', '完整规则快照', 'Code', 'JSON', hidden=1, reqd=1), f('policy_digest', '规则摘要', hidden=1),
    f('changed_by', '确认人', 'Link', 'User', reqd=1), f('changed_at', '确认时间', 'Datetime', reqd=1), f('reason', '确认或修改原因', 'Small Text', reqd=1)])

write('Rehab Followup Task', [f('followup_plan', '随访计划', 'Link', 'Rehab Followup Plan', reqd=1), *identity,
    f('revision', '生成规则版本', 'Int'), f('node_keys', '原始节点标识', 'Code', 'JSON', hidden=1), f('node_label', '随访节点', 'Small Text', in_list_view=1),
    f('original_due_on', '原计划日期', 'Date', reqd=1), f('due_on', '当前随访日期', 'Date', reqd=1, in_list_view=1),
    f('assigned_to', '随访执行人', 'Link', 'User', reqd=1), f('assigned_role', '执行角色', reqd=1),
    f('status', '状态', 'Select', 'Pending\nCompleted\nNot Completed\nSuperseded\nCancelled', in_list_view=1),
    f('task_snapshot', '节点及问题快照', 'Code', 'JSON', hidden=1, reqd=1), f('snapshot_digest', '快照摘要', hidden=1), f('task_key', '节点唯一键', unique=1, hidden=1),
    f('completed_record', '完成随访记录', 'Link', 'Rehab Followup Record'), f('closed_reason', '关闭或替代原因', 'Small Text'), f('closed_at', '关闭时间', 'Datetime')])

write('Rehab Followup Record', [f('followup_plan', '随访计划', 'Link', 'Rehab Followup Plan', reqd=1), f('followup_task', '随访任务', 'Link', 'Rehab Followup Task', reqd=1),
    f('patient', '患者', 'Link', 'Patient', reqd=1), f('company', '机构', 'Link', 'Company', reqd=1), f('recorded_by', '实际记录人', 'Link', 'User', reqd=1),
    f('status', '状态', 'Select', 'Draft\nSubmitted\nDiscarded', in_list_view=1), f('performed_at', '实际联系时间', 'Datetime', in_list_view=1),
    f('outcome', '联系结果', 'Select', '\nCompleted\nNoAnswer\nDeclined\nUnable', in_list_view=1),
    f('task_snapshot', '执行节点快照', 'Code', 'JSON', hidden=1, reqd=1), f('record_json', '随访回答及结论', 'Code', 'JSON', hidden=1, reqd=1),
    f('draft_key', '未归档草稿唯一键', unique=1, hidden=1), f('request_key', '建立请求键', unique=1, hidden=1), f('request_payload_digest', '建立请求摘要', hidden=1),
    f('submitted_at', '系统归档时间', 'Datetime'), f('content_digest', '归档摘要', hidden=1), f('submit_request_key', '归档请求键', hidden=1),
    f('discard_reason', '草稿弃用原因', 'Small Text'), f('discarded_by', '弃用操作人', 'Link', 'User'), f('discarded_at', '弃用时间', 'Datetime'), f('signature_status', '签章状态')])

write('Rehab Followup Event', [f('followup_plan', '随访计划', 'Link', 'Rehab Followup Plan', reqd=1), f('followup_task', '随访任务', 'Link', 'Rehab Followup Task'),
    f('record', '随访记录', 'Link', 'Rehab Followup Record'), f('action', '操作', reqd=1, in_list_view=1), f('actor', '操作人', 'Link', 'User', reqd=1),
    f('event_time', '操作时间', 'Datetime', reqd=1, in_list_view=1), f('reason', '原因或说明', 'Small Text'),
    f('before_snapshot', '操作前', 'Code', 'JSON', hidden=1), f('after_snapshot', '操作后', 'Code', 'JSON', hidden=1)])
