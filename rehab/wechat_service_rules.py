"""Service-account protocol values; templates never interpolate clinical data."""
from dataclasses import dataclass
from datetime import datetime
import hashlib,hmac,json,re
from urllib.parse import urlencode,urlsplit
from rehab.wecom_rules import ConfigurationError,Result

CHANNEL='WeChat Service Account'
CALLBACK='/rehab-wechat-verify'
VALUES={'notice','reference','detected_date','detected_datetime','detected_time','notification_count'}


@dataclass(frozen=True,repr=False)
class Profile:
    company:str
    app_id:str
    secret:str
    public_url:str
    template_id:str
    fields:tuple

    @property
    def fingerprint(self):
        return hashlib.sha256(json.dumps(self.__dict__,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def profile(value,site):
    if not isinstance(value,dict) or value.get('enabled') in (None,False,0):return None
    if type(value.get('enabled')) not in (bool,int) or value['enabled']!=1:raise ConfigurationError('启用值无效。')
    company=value.get('company');appid=value.get('app_id');secret=value.get('secret');url=value.get('public_url');tid=value.get('template_id');fields=value.get('fields')
    if not isinstance(company,str) or not company.strip() or len(company)>140:raise ConfigurationError('机构无效。')
    if not isinstance(appid,str) or not re.fullmatch(r'wx[0-9a-fA-F]{16}',appid):raise ConfigurationError('公众号编号无效。')
    if not isinstance(secret,str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,256}',secret):raise ConfigurationError('应用凭证无效。')
    if not isinstance(url,str):raise ConfigurationError('站点地址无效。')
    try:p=urlsplit(url);port=p.port
    except (TypeError,ValueError):raise ConfigurationError('站点地址无效。') from None
    if p.scheme!='https' or p.hostname!=site or port not in (None,443) or p.username or p.password or p.query or p.fragment or p.path not in ('','/'):
        raise ConfigurationError('须配置本康复站点的 HTTPS 根地址。')
    if not isinstance(tid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{10,128}',tid):raise ConfigurationError('实际模板编号无效。')
    if not isinstance(fields,dict) or not 1<=len(fields)<=10:raise ConfigurationError('须配置实际获准模板的字段映射。')
    for k,v in fields.items():
        if not isinstance(k,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,39}',k) or k in ('first','remark') or not isinstance(v,str) or v not in VALUES:raise ConfigurationError('模板只允许使用固定的无患者信息提示字段。')
    return Profile(company.strip(),appid,secret,url.rstrip('/'),tid,tuple(sorted(fields.items())))


def openid(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{16,128}',value):raise ValueError('公众号账号格式无效，请管理员重新核对。')
    return value


def state(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-f0-9]{64}',value):raise ValueError('微信身份验证请求无效或已失效。')
    return value


def authorization_url(config,opaque_state):
    return 'https://open.weixin.qq.com/connect/oauth2/authorize?'+urlencode(dict(appid=config.app_id,redirect_uri=config.public_url+CALLBACK,response_type='code',scope='snsapi_base',state=state(opaque_state)))+'#wechat_redirect'


def session_hash(key,user,sid):
    if not isinstance(key,str) or not key or not isinstance(sid,str) or not 16<=len(sid)<=256 or sid in ('Guest',user):raise ValueError('登录会话已失效，请重新登录后验证。')
    return hmac.new(key.encode(),f'wechat-service\0{user}\0{sid}'.encode(),hashlib.sha256).hexdigest()


def response(value):
    if not isinstance(value,dict) or type(value.get('errcode'))!=int:return Result('Unknown','INVALID_RESPONSE')
    if value['errcode']!=0:
        c=value['errcode'];return Result('Failed',f'PROVIDER_{c}' if -2**31<c<2**31 else 'PROVIDER_ERROR')
    mid=value.get('msgid')
    if type(mid)!=int or not 0<mid<2**64:return Result('Unknown','MISSING_MESSAGE_ID')
    return Result('Accepted','PROVIDER_ACCEPTED',str(mid))


def message(config,recipient,reference,detected_at):
    recipient=openid(recipient)
    if not isinstance(reference,str) or not re.fullmatch(r'[a-f0-9]{16}',reference):raise ValueError('通知编号无效。')
    at=detected_at if isinstance(detected_at,datetime) else datetime.fromisoformat(str(detected_at))
    if at.tzinfo:raise ValueError('通知时间必须使用站点时间。')
    values=dict(notice='有新的康复业务提示',reference=reference,detected_date=at.strftime('%Y-%m-%d'),detected_datetime=at.strftime('%Y-%m-%d %H:%M'),detected_time=at.strftime('%H:%M'),notification_count='1')
    return dict(touser=recipient,template_id=config.template_id,url=config.public_url+'/app/rehab-alerts',
        client_msg_id=reference,data={k:{'value':values[v]} for k,v in config.fields})
