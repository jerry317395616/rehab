"""Fixed-origin HTTPS, bounded responses, no redirects/retries or raw error logging."""
import json
import time
from urllib.request import Request,build_opener,HTTPSHandler,HTTPRedirectHandler,ProxyHandler
from urllib.parse import urlencode
from rehab.wecom_rules import Result,response

ORIGIN='https://qyapi.weixin.qq.com/cgi-bin/'
LIMIT=65536


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def request(path,params,payload=None):
    # Only these two provider paths are reachable; never accept a caller URL.
    if path not in ('gettoken','message/send'):raise ValueError('不支持的渠道操作。')
    data=None if payload is None else json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()
    req=Request(ORIGIN+path+'?'+urlencode(params),data=data,headers={'Content-Type':'application/json; charset=utf-8'},method='GET' if data is None else 'POST')
    with build_opener(ProxyHandler({}),HTTPSHandler(),NoRedirect()).open(req,timeout=8) as result:
        chunks=[];size=0;deadline=time.monotonic()+8
        while True:
            if time.monotonic()>deadline:raise TimeoutError('渠道响应超时。')
            chunk=result.read1(min(8192,LIMIT+1-size))
            if not chunk:break
            size+=len(chunk)
            if size>LIMIT:raise ValueError('渠道响应过大。')
            chunks.append(chunk)
        raw=b''.join(chunks)
        return json.loads(raw.decode('utf-8'))


def token(config):
    try:
        value=request('gettoken',{'corpid':config.corp_id,'corpsecret':config.secret})
        if not isinstance(value,dict) or type(value.get('errcode'))!=int or value['errcode']!=0:return None
        token=value.get('access_token');ttl=value.get('expires_in')
        if not isinstance(token,str) or not token or len(token)>4096 or type(ttl)!=int or not 60<ttl<=86400:return None
        return token,ttl-60
    except Exception:
        # Exceptions contain URLs, access tokens or provider account identifiers.
        return None


def send(access_token,payload):
    try:return response(request('message/send',{'access_token':access_token},payload))
    except Exception:return Result('Unknown','TRANSPORT_UNCERTAIN')
