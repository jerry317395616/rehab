"""Fixed WeChat origins. OAuth tokens remain transient server-side values."""
import json,time
from urllib.request import Request,build_opener,HTTPSHandler,ProxyHandler
from urllib.parse import urlencode
from rehab.wecom_transport import NoRedirect,LIMIT
from rehab.wechat_service_rules import openid,response
from rehab.wecom_rules import Result

PATHS={'stable_token':'cgi-bin/stable_token','send':'cgi-bin/message/template/send','exchange':'sns/oauth2/access_token'}


def request(operation,params=None,payload=None):
    if operation not in PATHS:raise ValueError('不支持的渠道操作。')
    url='https://api.weixin.qq.com/'+PATHS[operation]+('?' + urlencode(params) if params else '')
    data=None if payload is None else json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()
    req=Request(url,data=data,headers={'Content-Type':'application/json; charset=utf-8'},method='GET' if data is None else 'POST')
    with build_opener(ProxyHandler({}),HTTPSHandler(),NoRedirect()).open(req,timeout=8) as result:
        chunks=[];size=0;deadline=time.monotonic()+8
        while True:
            if time.monotonic()>deadline:raise TimeoutError()
            chunk=result.read1(min(8192,LIMIT+1-size))
            if not chunk:break
            size+=len(chunk)
            if size>LIMIT:raise ValueError()
            chunks.append(chunk)
        return json.loads(b''.join(chunks).decode('utf-8'))


def token(config):
    try:
        value=request('stable_token',payload=dict(grant_type='client_credential',appid=config.app_id,secret=config.secret,force_refresh=False))
        if not isinstance(value,dict) or ('errcode' in value and (type(value['errcode'])!=int or value['errcode']!=0)):return None
        access=value.get('access_token');ttl=value.get('expires_in')
        if not isinstance(access,str) or not 1<=len(access)<=4096 or type(ttl)!=int or not 60<ttl<=86400:return None
        return access,ttl-60
    except Exception:return None


def exchange(config,code):
    try:
        value=request('exchange',params=dict(appid=config.app_id,secret=config.secret,code=code,grant_type='authorization_code'))
        if not isinstance(value,dict):return None,'Unknown'
        if 'errcode' in value and (type(value['errcode'])!=int or value['errcode']!=0):return None,'Failed'
        if value.get('scope')!='snsapi_base' or value.get('is_snapshotuser') not in (None,0) or not isinstance(value.get('access_token'),str) or not value['access_token'] or type(value.get('expires_in'))!=int or value['expires_in']<=0:return None,'Unknown'
        return openid(value.get('openid')),'Verified'
    except ValueError:return None,'Unknown'
    except Exception:return None,'Unknown'


def send(access_token,payload):
    try:return response(request('send',params={'access_token':access_token},payload=payload))
    except Exception:return Result('Unknown','TRANSPORT_UNCERTAIN')
