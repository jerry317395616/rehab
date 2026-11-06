"""Single-purpose terminal and explicitly consented, one-use arrival credentials."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime,date
import base64,hashlib,hmac,re
from rehab.patient_portal_rules import canonical,digest,text,consent

ROLE='Rehab Checkin Terminal'
STATION='Rehab Checkin Station'
PASS='Rehab Arrival Pass'
EVENT='Rehab Checkin Station Event'
DOCTYPES=(STATION,PASS,EVENT)
PREFIX='rehab-arrival:v1:'
SECONDS=60
OPERATION=ContextVar('rehab_kiosk_operation',default=None)
POLICY={'version':'rehab-kiosk-arrival-v1','text':'本人已核对所选机构、现场终端及当天治疗安排，自愿生成60秒内一次有效的到诊码，允许所选终端扫描并经现场点击确认后登记本人本次行政到诊。终端仅显示签到结果，不显示姓名、病情或联系方式。请保管本人手机，不转发二维码；二维码不能代替医院现场身份核对。签到不代表接单、治疗、签章或收费。本人可在使用前撤销本码；错误签到可联系医院留痕作废。'}

@contextmanager
def operation(action):
 token=OPERATION.set(action)
 try:yield
 finally:OPERATION.reset(token)

def station_content(value,day):
 keys={'title','company','kiosk_user','location','expires_on'}
 if not isinstance(value,dict) or set(value)!=keys:raise ValueError('签到终端配置字段无效。')
 result={k:text(value[k],label,limit) for k,label,limit in [('title','终端名称',100),('company','机构',140),('kiosk_user','终端专用账号',140),('location','现场位置',200),('expires_on','有效日期',10)]}
 try:end=date.fromisoformat(result['expires_on']);start=date.fromisoformat(str(day))
 except (ValueError,TypeError):raise ValueError('终端有效日期无效。') from None
 if end<start or (end-start).days>366:raise ValueError('终端有效期须为今天起366天内的明确日期。')
 return result

def parse(value):
 if not isinstance(value,str) or not re.fullmatch(re.escape(PREFIX)+r'[A-Za-z0-9_-]{43}',value):raise ValueError('请扫描本人当前为本终端生成的到诊码，不接受网址、患者编号或其他条码。')
 return value

def token(secret,nonce,binding):
 if not isinstance(secret,str) or len(secret)<24 or not isinstance(nonce,str) or not re.fullmatch('[0-9a-f]{64}',nonce):raise ValueError('站点安全密钥或签到随机源不可用。')
 return PREFIX+base64.urlsafe_b64encode(hmac.new(secret.encode(),(PREFIX+nonce+':'+digest(binding)).encode(),hashlib.sha256).digest()).decode().rstrip('=')

def token_hash(value):return hashlib.sha256(parse(value).encode()).hexdigest()

def valid_window(issued,expires,clock,task_end):
 issued,expires,clock,task_end=[datetime.fromisoformat(str(x)) for x in (issued,expires,clock,task_end)]
 if issued>clock or expires<=issued or (expires-issued).total_seconds()>SECONDS or clock>=expires or expires>task_end:raise ValueError('到诊码已失效，请本人重新核对并生成。')
 return True

def allowed_request(path,cmd=''):
 if not isinstance(path,str) or not isinstance(cmd,str):return False
 match=re.fullmatch(r'/api/(?:v[12]/)?method/([^/]+)/?',path)
 if path.startswith('/api/') and not match:return False
 routed=match[1] if match else ''
 if cmd and routed and cmd!=routed:return False
 method=cmd or routed
 methods={'login','logout','web_logout','frappe.core.doctype.user.user.update_password'}|{'rehab.kiosk_api.'+m for m in ('get_status','preview','confirm')}
 methods|={'rehab.treatment_v9_checkin.'+m for m in ('kiosk_status','kiosk_preview','kiosk_confirm','kiosk_help')}
 if method:return method in methods
 return path in ('/','/login','/logout','/update-password','/rehab-kiosk','/rehab/checkin-terminal') or path.startswith('/assets/')
