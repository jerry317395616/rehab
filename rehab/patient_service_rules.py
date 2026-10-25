"""Administrative arrival and voluntary service feedback contracts, never clinical execution."""
from datetime import datetime
import base64
import hashlib
import hmac
import json
import re
from rehab.patient_portal_rules import canonical, digest, text, consent, page

CODE = 'Rehab Visit Code'
CHECKIN = 'Rehab Visit Checkin'
FORM = 'Rehab Feedback Form'
RESPONSE = 'Rehab Feedback Response'
EVENT = 'Rehab Patient Service Event'
DOCTYPES = (CODE, CHECKIN, FORM, RESPONSE, EVENT)
CODE_PREFIX = 'rehab-visit:v1:'
TOKEN_SECONDS = 120
VISIT_POLICY = {
    'version': 'rehab-visit-consent-v1',
    'text': '本人已核对本次机构、项目和预约时间，自愿确认本次到诊签到。医院保存本人确认、现场核对及签到留痕。签到不代表已接单、完成治疗、完成签章或产生费用；发现错误可联系医院登记作废，原留痕保留。',
}
FEEDBACK_POLICY = {
    'version': 'rehab-feedback-consent-v1',
    'text': '本人自愿就本次实际服务提交评价，并同意医院在现有资料权限内用于服务改进。评价不影响正常诊疗，不代表疗效判定；医院不能代改原始分数。本人可以撤回评价的后续统计使用，撤回及原记录保留审计留痕。此入口不自动发送外部消息。请勿在意见中填写病情、证件号码或联系方式。',
}


def parse_code(value):
    value = text(value, '就诊码', 100)
    if not re.fullmatch(re.escape(CODE_PREFIX) + r'[A-Za-z0-9_-]{43}', value):
        raise ValueError('请扫描本系统签发的就诊二维码，不能使用其他网址或条码。')
    return value


def make_code(secret, nonce, binding):
    if not isinstance(secret, str) or len(secret) < 24:
        raise ValueError('本站安全密钥不可用，暂不能签发就诊码。')
    if not isinstance(nonce, str) or not re.fullmatch('[0-9a-f]{64}', nonce):
        raise ValueError('就诊码随机源无效。')
    raw = hmac.new(secret.encode(), (CODE_PREFIX + nonce + ':' + digest(binding)).encode(), hashlib.sha256).digest()
    return CODE_PREFIX + base64.urlsafe_b64encode(raw).decode().rstrip('=')


def code_hash(value):
    return hashlib.sha256(parse_code(value).encode()).hexdigest()


def visit_window(starts_at, ends_at, clock):
    def dt(value):
        return datetime.fromisoformat(str(value))
    start, end, now = map(dt, (starts_at, ends_at, clock))
    if end <= start or start.date() != now.date() or now >= end:
        raise ValueError('仅可为医院时区内当天、尚未结束的治疗安排办理签到。')
    return True


def visit_ready(source, clock):
    task, order = source['task'], source['order']
    # Rehab Order deliberately stays docstatus=0; its guarded business workflow,
    # clinical review timestamp and signature state are separate from native submit.
    if (task['status'] not in ('Scheduled', 'Accepted') or order['docstatus'] != '0'
            or order['status'] not in ('Awaiting Signature', 'Authorized') or not order['reviewed_at']):
        raise ValueError('签到须对应已临床确认、未取消且未关闭的当天治疗安排；签到不会放行治疗。')
    return visit_window(task['starts_at'], task['ends_at'], clock)


def normalize_form(value):
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict) or set(value) != {'schema', 'title', 'instructions', 'review_due_on', 'questions'} or value['schema'] != 'rehab-feedback-form-v1':
        raise ValueError('评价问卷结构无效。')
    title = text(value['title'], '问卷名称')
    instructions = text(value['instructions'], '问卷说明', 2000)
    try:
        date = datetime.strptime(value['review_due_on'], '%Y-%m-%d').date().isoformat()
    except (ValueError, TypeError):
        raise ValueError('须明确问卷复核日期。') from None
    questions = value['questions']
    if not isinstance(questions, list) or not 1 <= len(questions) <= 20:
        raise ValueError('问卷须有1至20个问题。')
    out, seen = [], set()
    for row in questions:
        if not isinstance(row, dict) or set(row) != {'key', 'title', 'required', 'choices'}:
            raise ValueError('问卷题目结构无效。')
        key = text(row['key'], '题目键', 40)
        if not re.fullmatch('[a-z][a-z0-9_]{0,39}', key) or key in seen or type(row['required']) is not bool:
            raise ValueError('题目键须唯一，必答设置须为明确布尔值。')
        seen.add(key)
        choices = row['choices']
        if not isinstance(choices, list) or not 2 <= len(choices) <= 10:
            raise ValueError('每题须有2至10个选项。')
        normalized, keys = [], set()
        for choice in choices:
            if not isinstance(choice, dict) or set(choice) != {'key', 'label'}:
                raise ValueError('评价选项结构无效。')
            ck = text(choice['key'], '选项键', 30)
            if not re.fullmatch('[A-Za-z0-9_-]{1,30}', ck) or ck in keys:
                raise ValueError('同一题目的选项键须唯一。')
            keys.add(ck)
            normalized.append(dict(key=ck, label=text(choice['label'], '选项说明', 100)))
        out.append(dict(key=key, title=text(row['title'], '题目名称', 300), required=row['required'], choices=normalized))
    return dict(schema=value['schema'], title=title, instructions=instructions, review_due_on=date, questions=out)


def answers(form, value):
    form = normalize_form(form)
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict) or set(value) != {'choices', 'comment'} or not isinstance(value['choices'], dict):
        raise ValueError('评价答案结构无效。')
    choices = value['choices']
    if set(choices) - {q['key'] for q in form['questions']}:
        raise ValueError('评价包含不属于此问卷版本的题目。')
    out = {}
    for q in form['questions']:
        answer = choices.get(q['key'])
        if answer is None or answer == '':
            if q['required']:
                raise ValueError('请完成必答题：' + q['title'])
            continue
        if not isinstance(answer, str) or answer not in {c['key'] for c in q['choices']}:
            raise ValueError('选项不属于当前冻结问卷版本。')
        out[q['key']] = answer
    return dict(choices=out, comment=text(value['comment'], '补充意见', 2000, True))


def blueprint():
    labels = ['很不满意', '不满意', '一般', '满意', '很满意']
    return dict(schema='rehab-feedback-form-v1', title='康复服务体验评价',
                instructions='请根据本次实际服务体验自愿作答，评价不影响诊疗。请勿在意见中填写病情、证件或联系方式。',
                review_due_on='', questions=[dict(key=key, title=title, required=True,
                    choices=[dict(key=str(i+1), label=label) for i, label in enumerate(labels)])
                    for key, title in [('attitude', '服务态度'), ('communication', '沟通说明'), ('arrangement', '安排体验'), ('environment', '环境设施'), ('overall', '总体满意度')]])


def distribution(form, rows):
    """Counts of literal categories, without inventing interval scores or efficacy."""
    form = normalize_form(form)
    results = {q['key']: {c['key']: 0 for c in q['choices']} for q in form['questions']}
    for row in rows:
        value = answers(form, row)
        for key, answer in value['choices'].items():
            results[key][answer] += 1
    return results
