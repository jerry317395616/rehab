from pathlib import Path
import json

R = Path(__file__).resolve().parents[1] / 'rehab/rehab/doctype'
ROLES = ('Rehab Manager', 'Rehab Physician', 'Rehab Therapist', 'Rehab Nurse', 'Rehab Clinical Reviewer', 'Rehab Auditor')


def f(name, title, kind='Data', options=None, **kw):
    return dict(fieldname=name, label=title, fieldtype=kind, read_only=1, **({'options': options} if options else {}), **kw)


def write(name, fields, roles=ROLES):
    slug = name.lower().replace(' ', '_'); p = R / slug; p.mkdir(exist_ok=True)
    (p/'__init__.py').touch()
    (p/(slug+'.py')).write_text('from rehab.patient_service_models import PatientServiceDocument\n\nclass '+name.replace(' ', '')+'(PatientServiceDocument):\n    pass\n', encoding='utf-8')
    value = dict(doctype='DocType', name=name, module='Rehab', custom=0, engine='InnoDB', autoname='hash', track_changes=1, allow_rename=0,
                 field_order=[x['fieldname'] for x in fields], fields=fields,
                 permissions=[dict(role=r, read=1, select=1, **{key:0 for key in ('write','create','delete','submit','cancel','amend','report','export','import','share','print','email')}) for r in roles])
    (p/(slug+'.json')).write_text(json.dumps(value, ensure_ascii=False, indent=1)+'\n', encoding='utf-8')


scope = [f('access', '本人服务授权', 'Link', 'Rehab Patient Access', reqd=1, search_index=1),
         f('patient', '患者', 'Link', 'Patient', reqd=1, search_index=1), f('company', '机构', 'Link', 'Company', reqd=1, search_index=1)]
requests = [f('request_key', '原始请求键', unique=1, hidden=1), f('request_digest', '请求摘要', hidden=1)]
snapshot = [f('source_json', '冻结来源', 'Code', 'JSON'), f('source_digest', '来源摘要', hidden=1)]
policy = [f('policy_json', '本次本人同意文本', 'Code', 'JSON'), f('policy_digest', '同意文本摘要', hidden=1)]
write('Rehab Visit Code', [*scope, f('treatment_task', '当天治疗安排', 'Link', 'Rehab Treatment Task', reqd=1, search_index=1),
    f('issued_by', '现场签发人', 'Link', 'User', reqd=1), f('issued_at', '签发时间', 'Datetime', reqd=1), f('expires_at', '失效时间', 'Datetime', reqd=1),
    f('nonce', '签发随机源', hidden=1, permlevel=9), f('token_hash', '就诊码摘要', unique=1, hidden=1, permlevel=9),
    f('identity_reference', '实际现场核对依据', 'Small Text', reqd=1), f('status', '状态', 'Select', 'Issued\nRedeemed\nCancelled\nExpired', reqd=1, search_index=1),
    f('active_key', '有效就诊码键', unique=1, hidden=1), *snapshot, *requests], roles=())
write('Rehab Visit Checkin', [*scope, f('treatment_task', '治疗安排', 'Link', 'Rehab Treatment Task', reqd=1, search_index=1),
    f('visit_code', '原始就诊码', 'Link', 'Rehab Visit Code', reqd=1, unique=1), f('confirmed_by', '本人确认账号', 'Link', 'User', reqd=1),
    f('confirmed_at', '本人确认到诊时间', 'Datetime', reqd=1), f('status', '签到状态', 'Select', 'Confirmed\nVoided', reqd=1),
    f('service_key', '有效签到键', unique=1, hidden=1), f('voided_by', '作废人', 'Link', 'User'), f('voided_at', '作废时间', 'Datetime'),
    f('void_reason', '实际作废依据', 'Small Text'), *snapshot, *policy, *requests])
write('Rehab Feedback Form', [f('company', '机构', 'Link', 'Company', reqd=1, search_index=1), f('title', '评价问卷名称', reqd=1),
    f('family', '问卷版本系列', reqd=1, search_index=1), f('version', '版本', 'Int', reqd=1), f('version_key', '版本唯一键', unique=1, hidden=1), f('status', '状态', 'Select', 'Draft\nPublished\nSuperseded\nWithdrawn', reqd=1),
    f('review_due_on', '复核日期', 'Date', reqd=1), f('created_by', '建立人', 'Link', 'User', reqd=1), f('last_edited_by', '最近编辑人', 'Link', 'User', reqd=1),
    f('published_by', '发布人', 'Link', 'User'), f('published_at', '发布时间', 'Datetime'), f('withdraw_reason', '撤回说明', 'Small Text'),
    f('content_json', '问卷冻结内容', 'Code', 'JSON'), f('content_digest', '问卷摘要', hidden=1), *requests])
write('Rehab Feedback Response', [*scope, f('therapy_session', '本人实际治疗记录', 'Link', 'Therapy Session', reqd=1, search_index=1),
    f('feedback_form', '实际问卷版本', 'Link', 'Rehab Feedback Form', reqd=1), f('form_family', '问卷系列', reqd=1, search_index=1),
    f('response_key', '此服务和系列唯一键', unique=1, hidden=1), f('submitted_by', '实际本人账号', 'Link', 'User', reqd=1), f('submitted_at', '提交时间', 'Datetime', reqd=1),
    f('status', '使用状态', 'Select', 'Submitted\nWithdrawn', reqd=1), f('withdrawn_at', '本人撤回时间', 'Datetime'), f('withdraw_reason', '本人撤回说明', 'Small Text'),
    f('case_status', '医院处理状态', 'Select', 'Open\nAcknowledged\nClosed', reqd=1), f('form_json', '实际问卷内容', 'Code', 'JSON'), f('form_digest', '问卷摘要', hidden=1),
    f('answers_json', '本人实际评价', 'Code', 'JSON'), f('answers_digest', '评价摘要', hidden=1), *snapshot, *policy, *requests])
write('Rehab Patient Service Event', [f('reference_doctype', '原始记录类型', 'Link', 'DocType', reqd=1), f('reference_name', '原始记录', 'Dynamic Link', 'reference_doctype', reqd=1, search_index=1),
    f('patient', '患者', 'Link', 'Patient', search_index=1), f('company', '机构', 'Link', 'Company', reqd=1, search_index=1),
    f('actor', '实际操作人', 'Link', 'User', reqd=1), f('event_time', '发生时间', 'Datetime', reqd=1), f('action', '动作', reqd=1), f('detail', '实际说明', 'Code', reqd=1), f('content_digest', '当时摘要', hidden=1)])
print('Five own administrative service doctypes; no native clinical permission or schema changes.')
