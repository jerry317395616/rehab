"""Pure referral workflow decisions; authorization and source checks belong to the API."""
from datetime import datetime

STATES = ('Submitted', 'Returned', 'Accepted', 'Feedback')
OUTCOMES = ('Suitable', 'Not Suitable', 'Deferred')


def text(value, label, maximum=4000, required=True):
    if not isinstance(value, str):
        raise ValueError(f'{label}格式无效。')
    value = value.strip()
    if (required and not value) or len(value) > maximum:
        raise ValueError(f'{label}不能为空或超过长度限制。')
    return value


def application(value):
    """Validate submitted information without inventing clinical findings."""
    if not isinstance(value, dict) or set(value) != {'reason', 'clinical_question', 'contact', 'expected_at'}:
        raise ValueError('请完整填写转介申请。')
    result = {k: text(value[k], label, maximum) for k, label, maximum in (
        ('reason', '转介原因', 4000), ('clinical_question', '临床问题', 4000), ('contact', '联系人', 500))}
    raw = text(value['expected_at'], '期望时间', 30)
    try:
        at = datetime.fromisoformat(raw)
    except ValueError:
        raise ValueError('期望时间格式无效。') from None
    if at.tzinfo:
        raise ValueError('期望时间须使用医院本地时间。')
    result['expected_at'] = at.isoformat(sep=' ')
    return result


def feedback(value):
    if not isinstance(value, dict) or set(value) != {'outcome', 'assessment', 'plan', 'reason', 'reassessment'}:
        raise ValueError('请完整填写接诊反馈。')
    if value['outcome'] not in OUTCOMES:
        raise ValueError('请选择实际接诊结果。')
    out = {'outcome': value['outcome']}
    out['assessment'] = text(value['assessment'], '评估结论', 8000, required=value['outcome']=='Suitable')
    out['plan'] = text(value['plan'], '后续计划', 8000, required=value['outcome']=='Suitable')
    out['reason'] = text(value['reason'], '不适宜或暂缓原因', 4000, required=value['outcome']!='Suitable')
    out['reassessment'] = text(value['reassessment'], '重新评估条件', 4000, required=value['outcome']!='Suitable')
    return out


def transition(status, action, *, is_requester=False, is_recipient=False, is_rehab_clinician=False):
    """Return next state; actor eligibility never substitutes for source authorization."""
    if status not in STATES:
        raise ValueError('转介状态无效。')
    if action == 'resubmit' and status == 'Returned' and is_requester:
        return 'Submitted'
    if action == 'return' and status == 'Submitted' and is_recipient and is_rehab_clinician:
        return 'Returned'
    if action == 'accept' and status == 'Submitted' and is_recipient and is_rehab_clinician:
        return 'Accepted'
    if action == 'transfer' and status in ('Submitted', 'Accepted') and is_recipient and is_rehab_clinician:
        return 'Submitted'
    if action == 'feedback' and status == 'Accepted' and is_recipient and is_rehab_clinician:
        return 'Feedback'
    if action == 'correct_feedback' and status == 'Feedback' and is_recipient and is_rehab_clinician:
        return 'Feedback'
    raise ValueError('当前状态或岗位不允许此操作。')
