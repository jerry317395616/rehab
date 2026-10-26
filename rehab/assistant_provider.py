"""Use installed I-ONE credentials; bounded read-only completion transport."""
import json
from urllib.request import Request,build_opener,HTTPRedirectHandler
import frappe
from rehab.assistant_rules import endpoint
from rehab.patient_portal_rules import digest


class ProviderUnavailable(Exception):pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def available():
    if 'ione_core' not in frappe.get_installed_apps():return False
    d=frappe.get_single('I-ONE Settings')
    return bool(d.enable_ai and d.provider=='OpenAI Compatible' and d.llm_base_url and d.model_name)


def settings(location):
    if 'ione_core' not in frappe.get_installed_apps():raise ProviderUnavailable('NotInstalled')
    d=frappe.get_single('I-ONE Settings')
    if not d.enable_ai or d.provider!='OpenAI Compatible' or not d.llm_base_url or not d.model_name:raise ProviderUnavailable('NotConfigured')
    try:base=endpoint(d.llm_base_url,location)
    except ValueError:raise ProviderUnavailable('InvalidConfiguration') from None
    # No endpoint, credentials or request content is projected to ordinary users.
    return d,dict(provider='I-ONE',base=base,model=d.model_name,location=location)


def complete(messages,location,expected_digest,request_id):
    d,snapshot=settings(location)
    if digest(snapshot)!=expected_digest:raise ProviderUnavailable('ConfigurationChanged')
    key=d.get_password('api_key',raise_exception=False);headers={'Content-Type':'application/json','Accept':'application/json','X-Rehab-Request-ID':request_id}
    if key:headers['Authorization']='Bearer '+key
    payload=dict(model=snapshot['model'],messages=messages,temperature=0.1,max_tokens=2400,stream=False)
    try:
        req=Request(snapshot['base']+'/chat/completions',data=json.dumps(payload,ensure_ascii=False).encode(),headers=headers,method='POST')
        with build_opener(NoRedirect()).open(req,timeout=45) as r:
            raw=r.read(2*1024*1024+1)
            if len(raw)>2*1024*1024:raise ProviderUnavailable('ResponseTooLarge')
            data=json.loads(raw.decode('utf-8'));message=data['choices'][0]['message']
            if message.get('tool_calls') or message.get('function_call'):raise ProviderUnavailable('UnexpectedTools')
            value=message['content']
            if not isinstance(value,str):raise ProviderUnavailable('InvalidResponse')
            return value
    except ProviderUnavailable:raise
    except Exception:raise ProviderUnavailable('TransportOrResponseFailure') from None
