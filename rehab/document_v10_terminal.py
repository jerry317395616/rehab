"""Short-lived single-document capability, isolated from hospital staff sessions."""
from rehab.function_access import business_whitelist
import hashlib,hmac,json,secrets,math
from datetime import timedelta
from urllib.parse import quote
import frappe
from frappe.utils import get_datetime,now_datetime
from frappe.rate_limiter import rate_limit
from rehab import document_v10_store as S
from rehab.document_v10_models import controlled
from rehab.document_v10_signing import related,progress,current,child
from rehab.patient_portal_api import as_user
from rehab.patient_portal_rules import canonical
from rehab.assessment_rules import digest
from rehab.screening_api import atomic
from rehab.protocol_api import actor_lock,checked
from rehab.patient_v7_policy import request_id

def strokes_value(raw):
    if not isinstance(raw,list) or not 1<=len(raw)<=100:raise ValueError('请由本人完成真实手写签名。')
    count=0;distance=0
    for stroke in raw:
        if not isinstance(stroke,dict) or set(stroke)!={'points'} or not isinstance(stroke['points'],list) or not 2<=len(stroke['points'])<=2000:raise ValueError('签名笔迹格式无效。')
        previous=None
        for p in stroke['points']:
            if not isinstance(p,dict) or set(p)-{'x','y','t'} or not all(isinstance(p.get(k),(float,int)) and not isinstance(p.get(k),bool) and math.isfinite(p[k]) and 0<=p[k]<=1 for k in ('x','y')):raise ValueError('签名坐标无效。')
            if 't' in p and (not isinstance(p['t'],(int,float)) or isinstance(p['t'],bool) or not math.isfinite(p['t']) or not 0<=p['t']<=1e16):raise ValueError('签名时间数据无效。')
            if previous:distance+=math.hypot(p['x']-previous['x'],p['y']-previous['y'])
            previous=p;count+=1
    if count>10000 or distance<0.03:raise ValueError('签名区没有有效笔迹，请重新签署。')
    return raw

def open_session(doc,data):
    state=progress(doc);mode=data.get('mode')
    if mode not in ('patient','proxy') or not state['permissions']['proxy_capture' if mode=='proxy' else 'patient_capture']:S.deny('当前文书不能开启此确认终端。')
    if data.get('identity_confirmed') is not True:frappe.throw('请本人核对实际签署对象身份。')
    method=S.rule(S.text,data.get('identity_method',''),'核验方式',True,100);reference=S.rule(S.text,data.get('identity_reference',''),'核验依据',True,500)
    body=dict(mode=mode,document_digest=doc.content_digest,operator=frappe.session.user,identity_method=method,identity_reference=reference,
        expires_at=str(now_datetime()+timedelta(minutes=10)),patient_name=S.V.P.patient_doc(doc.patient).patient_name)
    if mode=='proxy':
        proxy=S.rule(S.object_value,data.get('proxy'));expected={'name','identity','relationship','basis','expires_at','scope','confirmed'}
        if set(proxy)-expected:frappe.throw('代理身份字段无效。')
        for key,label in [('name','代理人姓名'),('identity','独立身份证明'),('relationship','与患者关系'),('basis','临床代理准入依据'),('scope','本次签署范围')]:S.rule(S.text,proxy.get(key,''),label,True,2000)
        if proxy.get('confirmed') is not True:frappe.throw('须由有职责医师确认临床代理依据及本人委托核验。')
        expiry=get_datetime(proxy.get('expires_at'))
        if expiry<=now_datetime():frappe.throw('临床代理依据已过期。')
        body['proxy']=proxy;body['expires_at']=str(min(expiry,get_datetime(body['expires_at'])))
    # A later opening closes prior capabilities; an old browser cannot switch subject.
    for name in frappe.get_all(S.RECORD,filters={'kind':'TerminalSession','source_doctype':S.RECORD,'source_name':doc.name,'status':'Open'},pluck='name',limit_page_length=100):
        old=frappe.get_doc(S.RECORD,name)
        with controlled():old.status='Closed';old.save(ignore_permissions=True)
        S.log(old,'Terminal Replaced','当前文书重新核验后开启新会话，原能力失效。')
    secret=secrets.token_urlsafe(32);body['token_hash']=hashlib.sha256(secret.encode()).hexdigest()
    session=child(doc,'TerminalSession','本次文书独立确认终端',body,'Open')
    token=session.name+'.'+secret
    return dict(name=doc.name,session=session.name,status='Open',expires_at=body['expires_at'],expires_in=max(0,int((get_datetime(body['expires_at'])-now_datetime()).total_seconds())),terminal_url='/rehab/document-sign#token='+quote(token),
        message='请在独立患者终端打开本次链接；医护登录窗口不可代签。链接十分钟内有效，仅用于本次文书。')

def authorized(token,lock=False,allow_captured=True):
    if frappe.session.user!='Guest':frappe.throw('请在独立患者终端打开本次链接；当前已登录工作人员窗口不可办理本人确认。',frappe.PermissionError)
    if not isinstance(token,str) or len(token)>160 or token.count('.')!=1:S.deny('本次签署窗口已失效。')
    name,secret=token.split('.',1)
    if not frappe.db.exists(S.RECORD,{'name':name,'kind':'TerminalSession'}):S.deny('本次签署窗口已失效。')
    session=frappe.get_doc(S.RECORD,name,for_update=lock);body=S.value(session)
    if not hmac.compare_digest(body.get('token_hash',''),hashlib.sha256(secret.encode()).hexdigest()):S.deny('本次签署窗口已失效。')
    if session.status not in (('Open','Captured') if allow_captured else ('Open',)) or get_datetime(body['expires_at'])<=now_datetime():S.deny('本次签署窗口已结束或过期，请联系工作人员重新核验。')
    with as_user(session.author):
        doc=S.read(session.source_name,lock);current(doc)
        if body['document_digest']!=doc.content_digest or body['patient_name']!=S.V.P.patient_doc(doc.patient).patient_name:S.deny('患者身份或文书版本已变化，本次会话失效。')
        if body['mode']=='proxy' and get_datetime(body['proxy']['expires_at'])<=now_datetime():S.deny('临床代理核验依据已过期。')
        if session.status=='Open' and not progress(doc)['permissions']['proxy_capture' if body['mode']=='proxy' else 'patient_capture']:S.deny('当前已完成确认或核验人员授权已变化。')
    return session,doc,body

def terminal_view(session,doc,body):
    with as_user(session.author):
        from rehab.document_v10_documents import detail
        sections=detail(doc.name)['sections']
    name=body['patient_name'];signer=body.get('proxy',{}).get('name') if body['mode']=='proxy' else name
    return dict(name=doc.name,title=doc.title,revision=doc.revision,patient_display=(name[:1]+'*'*(max(1,len(name)-1))),signer_display=(signer[:1]+'*'*(max(1,len(signer)-1))),
        mode=body['mode'],sections=sections if session.status=='Open' else [],expires_at=body['expires_at'],expires_in=max(0,int((get_datetime(body['expires_at'])-now_datetime()).total_seconds())),status=session.status,capture=body.get('receipt'),document_digest=doc.content_digest)

@business_whitelist(allow_guest=True,methods=['POST'])
@rate_limit(limit=60,seconds=60)
def get_session(token):
    session,doc,body=authorized(token)
    return terminal_view(session,doc,body)

@business_whitelist(allow_guest=True,methods=['POST'])
@rate_limit(limit=20,seconds=60)
@atomic
def capture(token,request,strokes,confirmed=False):
    session,doc,body=authorized(token,True);request=checked(request_id,request)
    if session.status=='Captured':return body['receipt']
    if confirmed is not True:frappe.throw('请本人阅读当前文书并主动确认签署意愿。')
    if isinstance(strokes,str) and len(strokes)>1000000:frappe.throw('签名笔迹数据过大，请清除后重新签署。')
    raw=checked(strokes_value,frappe.parse_json(strokes));operator=session.author
    with as_user(operator):
        doc=S.read(doc.name,True)
        if related(doc,{'PatientCapture'}):frappe.throw('本版本已完成本人或代理确认，不能再次采集。')
        evidence=child(doc,'PatientCapture','本人手写确认' if body['mode']=='patient' else '临床代理手写确认',dict(mode=body['mode'],document_digest=doc.content_digest,
            signer_name=body.get('proxy',{}).get('name') if body['mode']=='proxy' else body['patient_name'],proxy=body.get('proxy'),operator=operator,
            identity_method=body['identity_method'],identity_reference=body['identity_reference'],session=session.name,request=request,strokes=raw,
            evidence_type='非CA手写确认',signature_verified=False,captured_at=str(now_datetime())),'Captured')
    receipt=dict(name=doc.name,status='Captured',receipt=evidence.name,revision=doc.revision,evidence_type='非CA手写确认',captured_at=str(evidence.creation))
    body['receipt']=receipt
    with controlled():
        session.content_json=canonical(body);session.content_digest=digest(body);session.status='Captured';session.save(ignore_permissions=True)
        # Token principal and clinical operator remain distinct in the evidence.
        frappe.get_doc(dict(doctype=S.EVENT,record=evidence.name,actor='Guest',action='Patient Terminal Captured',after_digest=evidence.content_digest,snapshot_json=canonical(receipt),note='签署人通过限定文书会话本人确认；非CA证书签名。')).insert(ignore_permissions=True)
    return receipt

@business_whitelist(allow_guest=True,methods=['POST'])
@atomic
def close(token):
    session,doc,body=authorized(token,True)
    with controlled():session.status='Closed';session.save(ignore_permissions=True)
    return dict(status='Closed')
