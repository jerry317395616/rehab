"""Versioned, explicit acknowledgements; collected marks are never CA evidence."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
from rehab.patient_portal_rules import canonical, digest, text, consent

TEMPLATE = 'Rehab Consent Template'
CASE = 'Rehab Consent Case'
SIGNATURE = 'Rehab Consent Signature'
EVENT = 'Rehab Consent Event'
DOCTYPES = (TEMPLATE, CASE, SIGNATURE, EVENT)
OPERATION = ContextVar('rehab_consent_operation', default=None)
PARTIES = {'Patient': '患者本人', 'Physician': '康复医师', 'Therapist': '治疗师', 'Nurse': '护士'}
ROLES = {p: 'Rehab ' + p for p in PARTIES if p != 'Patient'}
WARNING = '签署采集记录未通过CA验签，不代表医嘱授权，不放行治疗或计费。'


@contextmanager
def operation(action):
    token = OPERATION.set(action)
    try:
        yield
    finally:
        OPERATION.reset(token)


def object_value(value, keys):
    if isinstance(value, str):
        if len(value) > 180000:
            raise ValueError('提交内容过大。')
        value = json.loads(value)
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError('提交字段无效。')
    return value


def template_content(value):
    v = object_value(value, ('title', 'purpose', 'body', 'parties'))
    purpose = v['purpose']
    if purpose not in ('ClinicalConsent', 'AssessmentSigning', 'TreatmentSigning'):
        raise ValueError('文书用途无效。')
    parties = v['parties']
    if not isinstance(parties, list) or not 2 <= len(parties) <= 4 or any(type(p) is not str or p not in PARTIES for p in parties) or len(set(parties)) != len(parties) or 'Patient' not in parties:
        raise ValueError('须包括患者本人及适用的工作人员，且各参与方不可重复。')
    if purpose == 'ClinicalConsent' and 'Physician' not in parties:
        raise ValueError('治疗知情同意须包括患者本人和医师。')
    if purpose == 'AssessmentSigning' and set(parties) != set(PARTIES):
        raise ValueError('评估签署须包括患者、医师、治疗师、护士四方。')
    if purpose == 'TreatmentSigning' and 'Therapist' not in parties:
        raise ValueError('治疗记录签署须包括患者本人及实际执行治疗师；医师、护士按医院模板要求追加。')
    return dict(title=text(v['title'], '文书标题', 140), purpose=purpose,
                body=text(v['body'], '医院审核的文书正文', 20000),
                parties=[p for p in PARTIES if p in parties])


def ink(value):
    """Store bounded numeric strokes, never executable SVG, HTML or uploaded images."""
    if isinstance(value, str):
        if len(value) > 128000:
            raise ValueError('手写轨迹过大。')
        value = json.loads(value)
    if not isinstance(value, list) or not 1 <= len(value) <= 40:
        raise ValueError('请在签名区域手写。')
    total = 0
    out = []
    for stroke in value:
        if not isinstance(stroke, list) or len(stroke) < 2:
            raise ValueError('手写轨迹不完整。')
        total += len(stroke)
        if total > 8000:
            raise ValueError('手写轨迹点数过多，请清除后重写。')
        for point in stroke:
            if not isinstance(point, list) or len(point) != 2 or any(type(x) is not int or not 0 <= x <= 1000 for x in point):
                raise ValueError('手写坐标无效。')
        out.append([list(p) for p in stroke])
    if not any(len({tuple(p) for p in s}) > 1 for s in out):
        raise ValueError('请完整手写签名，不能仅点按。')
    return out


def capture(value, expected_name):
    v = object_value(value, ('decision', 'method', 'typed_name', 'strokes', 'reason', 'confirmed'))
    consent(v['confirmed'])
    name = text(v['typed_name'], '本人姓名', 140)
    if name != expected_name:
        raise ValueError('输入姓名须与医院核对的本人姓名一致，不支持代签。')
    decision, method = v['decision'], v['method']
    if decision not in ('Confirm', 'Decline') or method not in ('Typed', 'Handwritten'):
        raise ValueError('签署决定或采集方式无效。')
    reason = text(v['reason'], '说明', 2000, decision == 'Confirm')
    if decision == 'Decline' or method == 'Typed':
        if v['strokes'] != []:
            raise ValueError('当前方式不接受手写轨迹。')
        strokes = []
    else:
        strokes = ink(v['strokes'])
    return dict(decision=decision, method=method, typed_name=name, strokes=strokes, reason=reason, confirmed=True)


def roster(value, parties, patient_user):
    value = object_value(value, set(parties) - {'Patient'})
    result = {'Patient': patient_user}
    for party in parties:
        if party != 'Patient':
            result[party] = text(value[party], '指定签署人')
    if len({u.casefold() for u in result.values()}) != len(result):
        raise ValueError('各参与方须使用不同的本人账号，不支持一人兼签。')
    return result
