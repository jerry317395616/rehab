"""Provider configuration and responses. No Frappe dependency or clinical payloads."""
from dataclasses import dataclass
import hashlib
import hmac
import json
import re
from urllib.parse import urlsplit
from rehab.alert_delivery_rules import external_id


class ConfigurationError(ValueError):
    pass


@dataclass(frozen=True, repr=False)
class Profile:
    company: str
    corp_id: str
    agent_id: int
    secret: str
    public_url: str

    @property
    def fingerprint(self):
        raw=json.dumps(self.__dict__,sort_keys=True,separators=(',',':')).encode()
        return hashlib.sha256(raw).hexdigest()


def profile(value,site):
    if not isinstance(value,dict) or value.get('enabled') in (None,False,0):return None
    if type(value.get('enabled')) not in (bool,int) or value['enabled']!=1:raise ConfigurationError('启用值无效。')
    company=value.get('company');corp=value.get('corp_id');secret=value.get('secret');agent=value.get('agent_id');url=value.get('public_url')
    if not isinstance(company,str) or not company.strip() or len(company)>140:raise ConfigurationError('机构无效。')
    if not isinstance(corp,str) or not re.fullmatch(r'[A-Za-z0-9_-]{4,128}',corp):raise ConfigurationError('企业编号无效。')
    if type(agent)!=int or not 0<agent<2**31:raise ConfigurationError('应用编号无效。')
    if not isinstance(secret,str) or not re.fullmatch(r'[A-Za-z0-9_-]{10,256}',secret):raise ConfigurationError('应用凭证无效。')
    if not isinstance(url,str):raise ConfigurationError('站点地址无效。')
    try:p=urlsplit(url);port=p.port
    except ValueError:raise ConfigurationError('站点地址无效。') from None
    if p.scheme!='https' or p.hostname!=site or port not in (None,443) or p.username or p.password or p.query or p.fragment or p.path not in ('','/'):
        raise ConfigurationError('须配置本康复站点的 HTTPS 根地址。')
    return Profile(company.strip(),corp,agent,secret,url.rstrip('/'))


@dataclass(frozen=True)
class Result:
    status: str
    code: str
    message_id: str=''


def response(value):
    if not isinstance(value,dict) or type(value.get('errcode'))!=int:return Result('Unknown','INVALID_RESPONSE')
    code=value['errcode']
    if code!=0:return Result('Failed',f'PROVIDER_{code}' if -2**31<code<2**31 else 'PROVIDER_ERROR')
    if any(value.get(k) for k in ('invaliduser','invalidparty','invalidtag','unlicenseduser')):return Result('Failed','RECIPIENT_REJECTED')
    mid=value.get('msgid')
    if not isinstance(mid,str) or not re.fullmatch(r'[A-Za-z0-9_.\-=]{1,256}',mid):return Result('Unknown','MISSING_MESSAGE_ID')
    return Result('Accepted','PROVIDER_ACCEPTED',mid)


def message(config,recipient,*,reference=None,code=None):
    recipient=external_id(recipient)
    if (reference is None)==(code is None):raise ValueError('通知用途无效。')
    if code is not None:
        if not isinstance(code,str) or not re.fullmatch(r'\d{6}',code):raise ValueError('验证码无效。')
        content=f'康复通知渠道验证码：{code}，5分钟内有效。仅在本人发起验证时使用，请勿转发。'
    else:
        if not isinstance(reference,str) or not re.fullmatch(r'[a-f0-9]{16}',reference):raise ValueError('通知编号无效。')
        content=f'您有一条康复业务提示，请登录系统的预警中心查看并处理。通知编号：{reference}\n{config.public_url}/app/rehab-alerts'
    return dict(touser=recipient,msgtype='text',agentid=config.agent_id,text={'content':content},
        safe=1,enable_duplicate_check=1,duplicate_check_interval=1800)


def code_hash(key,binding,challenge,code):
    if not isinstance(key,str) or not key:raise ValueError('站点加密密钥不可用。')
    return hmac.new(key.encode(),f'{binding}\0{challenge}\0{code}'.encode(),hashlib.sha256).hexdigest()
