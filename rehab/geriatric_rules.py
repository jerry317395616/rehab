"""Non-diagnostic, clinician-authored comprehensive geriatric assessment content."""
from datetime import datetime

DOMAINS = (
    ('function', '日常生活与功能'), ('mobility', '活动能力与跌倒'),
    ('cognition', '认知与沟通'), ('mood', '情绪与睡眠'),
    ('nutrition', '营养与吞咽'), ('medication', '用药与共病'),
    ('sensory', '视听与感觉'), ('social', '社会支持与照护环境'),
)
STATES = ('', 'Concern', 'NoConcern', 'Unable', 'NotApplicable')


def text(value, label, limit=4000):
    if not isinstance(value, str): raise ValueError(f'{label}须为文本。')
    value = value.strip()
    if len(value) > limit: raise ValueError(f'{label}长度超过限制。')
    return value


def empty():
    return {'schema': 'rehab-cga-v1', 'assessed_at': '',
            'domains': {key: {'state': '', 'note': '', 'assessment_task': ''} for key, _ in DOMAINS},
            'conclusion': '', 'plan': ''}


def normalize(value, final=False):
    if not isinstance(value, dict) or set(value) != {'schema','assessed_at','domains','conclusion','plan'} or value.get('schema') != 'rehab-cga-v1':
        raise ValueError('评估内容格式无效。')
    domains = value['domains']
    if not isinstance(domains, dict) or set(domains) != {key for key, _ in DOMAINS}:
        raise ValueError('评估维度不完整。')
    result = empty(); result['assessed_at'] = text(value['assessed_at'], '实际评估时间', 32)
    if result['assessed_at']:
        try: datetime.strptime(result['assessed_at'], '%Y-%m-%d %H:%M:%S')
        except ValueError: raise ValueError('实际评估时间格式无效。') from None
    result['conclusion'] = text(value['conclusion'], '综合评估结论')
    result['plan'] = text(value['plan'], '后续计划')
    for key, title in DOMAINS:
        row = domains[key]
        if not isinstance(row, dict) or set(row) != {'state','note','assessment_task'} or row['state'] not in STATES:
            raise ValueError(f'{title}内容无效。')
        result['domains'][key] = {'state': row['state'], 'note': text(row['note'], title+'记录'),
                                  'assessment_task': text(row['assessment_task'], title+'关联量表', 140)}
        if final and (not row['state'] or not result['domains'][key]['note']):
            raise ValueError(f'归档前须选择{title}的状态并记录依据或未评估原因。')
    if final and not all((result['assessed_at'],result['conclusion'],result['plan'])):
        raise ValueError('归档前须填写实际评估时间、综合结论和后续计划。')
    return result
