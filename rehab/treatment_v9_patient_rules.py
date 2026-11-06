"""A caregiver can receive one revocable administrative arrival scope, never clinical consent."""
import base64, hashlib, hmac, re
from datetime import datetime, time
from rehab.patient_portal_rules import canonical, digest

DOCTYPE='Rehab Arrival Delegation'
PREFIX='rehab-delegated:v9:'
POLICY={'version':'rehab-arrival-delegation-v9','text':'本人授权所选照护者仅代办所选患者、当日治疗预约及现场终端的行政签到。授权不包含病历查询、治疗执行、医嘱确认、患者临床同意、电子签章或费用操作；本人可随时撤回。改约、出院、原患者授权失效时立即停止代办。'}

def expiry(value, now, starts_at, ends_at):
    try:end=datetime.fromisoformat(str(value));start=datetime.fromisoformat(str(starts_at));finish=datetime.fromisoformat(str(ends_at))
    except (TypeError,ValueError):raise ValueError('请填写明确的当日授权截止时间。') from None
    if any(v.tzinfo for v in (end,start,finish,now)) or start.date()!=now.date() or finish<=start or not now<end<=min(finish,datetime.combine(now.date(),time.max)):
        raise ValueError('代办授权只能覆盖本日这一治疗预约，截止时间须晚于当前且不超过预约结束。')
    return end

def token(secret,nonce,binding):
    if not isinstance(secret,str) or len(secret)<24 or not re.fullmatch('[a-f0-9]{64}',nonce or ''):raise ValueError('安全密钥或随机源不可用。')
    mac=hmac.new(secret.encode(),(PREFIX+nonce+':'+digest(binding)).encode(),hashlib.sha256).digest()
    return PREFIX+base64.urlsafe_b64encode(mac).decode().rstrip('=')

def parse(value):
    if not isinstance(value,str) or not re.fullmatch(re.escape(PREFIX)+r'[A-Za-z0-9_-]{43}',value):raise ValueError('请选择当前本人获授权的代办到诊码。')
    return value

def token_hash(value):return hashlib.sha256(parse(value).encode()).hexdigest()
