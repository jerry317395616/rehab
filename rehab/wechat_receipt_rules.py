"""WeChat safe-mode envelopes and normalized, non-clinical delivery receipts."""
from dataclasses import dataclass
import base64,hashlib,hmac,json,re,struct
from xml.etree import ElementTree
from rehab.assessment_rules import digest
from rehab.wechat_service_rules import openid
from rehab.wecom_rules import ConfigurationError

LIMIT=65536
SKEW=300
RECEIPT='Rehab Alert Provider Receipt'
FIELDS=('company','account_key','recipient_digest','message_id','status','provider_epoch','received_at','receipt_key','verifier_digest','packet_digest','status_digest')
PUBLIC_FIELDS=('status','provider_epoch','received_at')


@dataclass(frozen=True,repr=False)
class Profile:
    company:str
    app_id:str
    original_id:str
    token:str
    aes_key:str

    @property
    def fingerprint(self):return digest(self.__dict__)


def profile(value):
    if not isinstance(value,dict) or value.get('enabled') in (None,False,0):return None
    if type(value.get('enabled')) not in (bool,int) or value['enabled']!=1:raise ConfigurationError('回执启用值无效。')
    company=value.get('company');app=value.get('app_id');original=value.get('original_id');token=value.get('token');key=value.get('aes_key')
    if not isinstance(company,str) or not company.strip() or len(company)>140:raise ConfigurationError('回执机构无效。')
    if not isinstance(app,str) or not re.fullmatch(r'wx[0-9a-fA-F]{16}',app):raise ConfigurationError('回执公众号编号无效。')
    if not isinstance(original,str) or not re.fullmatch(r'[A-Za-z0-9_@.\-]{3,128}',original):raise ConfigurationError('公众号原始编号无效。')
    if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9]{3,32}',token):raise ConfigurationError('回执验证令牌无效。')
    aes_key(key)
    return Profile(company.strip(),app,original,token,key)


def aes_key(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9+/]{43}',value):raise ConfigurationError('回执加密密钥无效。')
    try:key=base64.b64decode(value+'=',validate=True)
    except ValueError:raise ConfigurationError('回执加密密钥无效。') from None
    if len(key)!=32 or base64.b64encode(key).decode().rstrip('=')!=value:raise ConfigurationError('回执加密密钥无效。')
    return key


def account_key(site,company,appid):return digest(['wechat-service-receipts-v1',site,company,appid])
def recipient_key(account,identity):return digest([account,openid(identity)])


def epoch(value):
    if type(value)==int:value=str(value)
    if not isinstance(value,str) or not re.fullmatch(r'[1-9][0-9]{0,11}',value):raise ValueError('无效时间。')
    return int(value)


def check_signature(token,timestamp,nonce,signature,now,encrypted=None):
    at=epoch(timestamp)
    if abs(at-now)>SKEW or not isinstance(nonce,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',nonce):raise ValueError('无效来源。')
    if not isinstance(signature,str) or not re.fullmatch(r'[a-f0-9]{40}',signature):raise ValueError('无效来源。')
    parts=[token,str(timestamp),nonce]
    if encrypted is not None:parts.append(encrypted)
    expected=hashlib.sha1(''.join(sorted(parts)).encode()).hexdigest()
    if not hmac.compare_digest(expected,signature):raise ValueError('无效来源。')


def _unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError('重复字段。')
        result[k]=v
    return result


def object_payload(raw):
    if not isinstance(raw,bytes) or not 0<len(raw)<=LIMIT:raise ValueError('无效消息长度。')
    try:text=raw.decode('utf-8-sig').strip()
    except UnicodeError:raise ValueError('无效编码。') from None
    if text.startswith('{'):
        value=json.loads(text,object_pairs_hook=_unique)
        if not isinstance(value,dict):raise ValueError('无效消息。')
        return value
    if '<!doctype' in text.lower() or '<!entity' in text.lower():raise ValueError('无效消息。')
    root=ElementTree.fromstring(text)
    if root.tag!='xml' or root.attrib or len(root)>32:raise ValueError('无效消息。')
    pairs=[]
    for child in root:
        if child.attrib or len(child) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',child.tag):raise ValueError('无效字段。')
        pairs.append((child.tag,child.text or ''))
    return _unique(pairs)


def decrypt(encrypted,config):
    if not isinstance(encrypted,str) or not 1<=len(encrypted)<=LIMIT or not re.fullmatch(r'[A-Za-z0-9+/]*={0,2}',encrypted):raise ValueError('无效密文。')
    raw=base64.b64decode(encrypted,validate=True)
    if not raw or len(raw)%16:raise ValueError('无效密文。')
    from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes
    key=aes_key(config.aes_key);d=Cipher(algorithms.AES(key),modes.CBC(key[:16])).decryptor();plain=d.update(raw)+d.finalize()
    count=plain[-1]
    if not 1<=count<=32 or len(plain)<count or not hmac.compare_digest(plain[-count:],bytes([count])*count):raise ValueError('无效密文。')
    plain=plain[:-count]
    if len(plain)<20:raise ValueError('无效消息。')
    length=struct.unpack('!I',plain[16:20])[0]
    if not 0<length<=LIMIT or 20+length>len(plain):raise ValueError('无效消息。')
    if not hmac.compare_digest(plain[20+length:],config.app_id.encode()):raise ValueError('公众号不符。')
    return plain[20:20+length]


def authenticated_payload(raw,config,params,now):
    if params.get('encrypt_type')!='aes':raise ValueError('仅支持安全模式。')
    outer=object_payload(raw);encrypted=outer.get('Encrypt')
    if outer.get('ToUserName')!=config.original_id or not isinstance(encrypted,str):raise ValueError('公众号不符。')
    check_signature(config.token,params.get('timestamp'),params.get('nonce'),params.get('msg_signature'),now,encrypted)
    plain=decrypt(encrypted,config);inner=object_payload(plain)
    if inner.get('ToUserName')!=config.original_id:raise ValueError('公众号不符。')
    return inner,hashlib.sha256(raw).hexdigest()


def normalized(inner,account,now):
    if inner.get('MsgType')!='event' or inner.get('Event')!='TEMPLATESENDJOBFINISH':return None
    who=openid(inner.get('FromUserName'));at=epoch(inner.get('CreateTime'))
    if at>now+SKEW:raise ValueError('无效事件时间。')
    mid=inner.get('MsgID')
    if type(mid)==int:mid=str(mid)
    if not isinstance(mid,str) or not re.fullmatch(r'[1-9][0-9]{0,19}',mid) or int(mid)>=2**64:raise ValueError('无效消息编号。')
    status=inner.get('Status')
    if not isinstance(status,str) or not 1<=len(status)<=256:raise ValueError('无效回报。')
    mapped={'success':'Delivered','failed:user block':'Rejected','failed: system failed':'Failed'}.get(status,'Unknown')
    sd=digest(status);recipient=recipient_key(account,who)
    return dict(account_key=account,recipient_digest=recipient,message_id=mid,status=mapped,provider_epoch=str(at),status_digest=sd,
        receipt_key=digest([account,recipient,mid,str(at),sd]))


def payload(row):
    return {k:str(row.get(k) or '') for k in FIELDS}


def validate(row):
    if row.get('status') not in ('Delivered','Rejected','Failed','Unknown'):raise ValueError('无效回报状态。')
    epoch(row.get('provider_epoch'))
    for k in ('account_key','recipient_digest','receipt_key','verifier_digest','packet_digest','status_digest','event_digest'):
        if not re.fullmatch(r'[a-f0-9]{64}',str(row.get(k) or '')):raise ValueError('回报摘要不符。')
    if row.get('event_digest')!=digest(payload(row)):raise ValueError('回报摘要不符。')
    if row.get('receipt_key')!=digest([row['account_key'],row['recipient_digest'],row['message_id'],str(row['provider_epoch']),row['status_digest']]):raise ValueError('回报关联摘要不符。')


def summarize(rows,overflow=False):
    if overflow:return dict(available=False,status=None,reason='too_many_reports')
    for r in rows:validate(r)
    kinds={r['status'] for r in rows}
    return dict(available=True,status=('None' if not kinds else next(iter(kinds)) if len(kinds)==1 else 'Conflict'),count=len(rows))
