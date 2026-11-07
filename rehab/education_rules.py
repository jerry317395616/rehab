"""Structured in-app education: explicit enrollment and immutable sent content."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
from rehab.knowledge_rules import canonical,text,confirmation
from rehab.assessment_rules import digest

ASSIGNMENT='Rehab Patient Education'
CONSENT='Rehab Education Consent'
EVENT='Rehab Education Event'
POLICY=dict(version='rehab-education-consent-v1',title='患者宣教服务确认',
    text='我同意本授权机构内已获临床权限的康复团队通过患者服务向我提供已审核的宣教资料，并记录资料首次打开及本人确认收到的时间。服务开启后，可查阅本机构此前发给本人的宣教资料。我可随时关闭此项服务。关闭后停止查阅和接收，已有发送及回执历史仍由医院保留。打开或确认收到资料不表示已完成训练、理解内容或同意治疗，不产生治疗执行或收费。',
    scopes=['assigned_education','education_open_receipt','education_received_receipt'])
_operation=ContextVar('rehab_education_operation',default=None)
def operation():return _operation.get()
@contextmanager
def education_operation(action):
    token=_operation.set(action)
    try:yield
    finally:_operation.reset(token)

def note(value):return text(value,'患者可见的发送说明',1000,True)

def recipients(value):
    if isinstance(value,str):value=json.loads(value)
    if not isinstance(value,list) or not 1<=len(value)<=20:raise ValueError('每次选择1至20个患者服务授权。')
    out=[text(item,'患者服务授权',140) for item in value]
    if len(set(out))!=len(out):raise ValueError('同一批不能重复选择患者服务授权。')
    return sorted(out)

def receipt_state(row):
    if row.get('status')!='Available':return row.get('status')
    return 'Acknowledged' if row.get('acknowledged_at') else 'Opened' if row.get('opened_at') else 'Available'

def patient_content(content):
    return {key:content[key] for key in ('title','category','impairment','summary','tags','blocks','references','review_due_on')}
