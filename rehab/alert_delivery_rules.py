"""External alert delivery: immutable consent and conservative transport states."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime,timedelta
import re

CHANNELS=('WeChat Service Account','WeCom')
POLICY={'version':'rehab-alert-external-consent-v1','text':'本人同意在医院核对的指定账号接收康复业务提示。消息仅提示登录系统查看，不包含患者姓名、病情、医嘱或联系方式。可以随时撤回；撤回后不再发送新的提示，已经发送的消息无法撤回。提示不能代替站内处理，也不证明消息已被阅读。'}
_operation=ContextVar('rehab_alert_delivery_operation',default=None)

@contextmanager
def delivery_operation(action):
    token=_operation.set(action)
    try:yield
    finally:_operation.reset(token)

def operation():return _operation.get()

def identifier(value,label,maximum=140):
    if not isinstance(value,str) or not value.strip() or value!=value.strip() or len(value)>maximum or any(ord(c)<32 for c in value):
        raise ValueError(label+'无效。')
    return value

def external_id(value):
    value=identifier(value,'渠道账号',128)
    if value.lower()=='@all' or any(c in value for c in '|,;<>"\'\\') or not re.fullmatch(r'[A-Za-z0-9_@.\-]+',value):
        raise ValueError('渠道账号格式无效，不支持群组、广播或多个接收人。')
    return value

def channel(value):
    if value not in CHANNELS:raise ValueError('通知渠道无效。')
    return value

def confirmed(value):
    # Frappe form-encoded calls serialize a JavaScript true as the text "true".
    if value is True or (type(value) is str and value=='true'):return True
    raise ValueError('须由接收人本人明确勾选同意。')

def identity_key(company,kind,value):
    company=identifier(company,'机构');kind=channel(kind);value=external_id(value)
    # WeCom user IDs are case-insensitive; public-account identifiers are not.
    return (company,kind,value.lower() if kind=='WeCom' else value)

def due(status,detected_at,consented_at,now):
    """Only unresolved events created after consent may enter the outbox."""
    if status not in ('Open','Acknowledged') or not detected_at or not consented_at:return False
    def parse(v):
        result=v if isinstance(v,datetime) else datetime.fromisoformat(str(v))
        if result.tzinfo:raise ValueError('通知时间不能包含时区。')
        return result
    created,consented,current=map(parse,(detected_at,consented_at,now))
    return consented<=created<=current and current-created<=timedelta(days=7)

def outcome(value):
    """A timeout after a request may have been accepted: never auto-resend it."""
    states={'accepted':'Accepted','rejected':'Failed','unknown':'Unknown','not_configured':'Waiting Configuration'}
    if value not in states:raise ValueError('未知通知结果。')
    return states[value]
