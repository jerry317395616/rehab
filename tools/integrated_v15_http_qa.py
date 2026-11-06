"""Read-only checks across the merged app through its isolated HTTP origin."""
import json
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

ROOT=Path('/home/zyd/frappe/operations/rehab-integrated-v15')
BASE='http://127.0.0.1:18123'
fixture=json.loads((ROOT/'qa-credentials.json').read_text())
company, dept, day=(fixture[k] for k in ('company','department','day'))
checks=[]


def session(user):
    client=build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
    credentials=fixture['users'][user]
    with client.open(Request(BASE+'/api/method/login',data=urlencode({
        'usr':credentials['user'],'pwd':credentials['password']}).encode()),timeout=30) as response:
        assert response.status==200
    return client


def invoke(client, method, args=None, csrf=None, expected=200):
    headers={'Accept':'application/json'}
    url=BASE+'/api/method/rehab.'+method
    if csrf:
        headers.update({'Content-Type':'application/json','X-Frappe-CSRF-Token':csrf})
        request=Request(url,headers=headers,data=json.dumps(args or {}).encode())
    else:
        request=Request(url+('?' + urlencode(args) if args else ''),headers=headers)
    try:
        response=client.open(request,timeout=60)
    except HTTPError as e:
        response=e
    with response:
        payload=json.load(response)
        assert response.status==expected, (method,response.status,payload.get('exc_type'))
    if expected==200:
        assert 'message' in payload, method
        checks.append(method)
        return payload['message']
    assert not isinstance(payload.get('message'),(dict,list))
    checks.append(method+':denied')


manager=session('manager')
boot=invoke(manager,'workbench_v15_api.bootstrap')
assert boot['site']=='test_rehab_release_v15_20261106'
caps=boot['capabilities']
assert set(caps['workbench_modules'])=={'01','02','03'}
assert set(caps['operations_modules'])=={'01','02','03','04'}
assert set(caps['equipment_modules'])=={'01','02','03'}
assert {'01','06'} <= set(caps['specialty_modules']) and '01' in caps['billing_modules']
assert '01' in caps['modules']
csrf=boot['csrf_token']
assert csrf
invoke(manager,'workbench_v15_api.department',dict(company=company,department=dept,day=day))
invoke(manager,'workbench_v15_api.inbox')
for section in ('09/01','09/04','10/02'):
    invoke(manager,'operations_v13_api.options',dict(section=section))
invoke(manager,'specialty_v14_api.options',dict(menu='01'),csrf=csrf)
invoke(manager,'specialty_v14_api.options',dict(menu='06'),csrf=csrf)
invoke(manager,'billing_v11_api.options',dict(company=company),csrf=csrf)
invoke(manager,'admin_team_api.departments')
invoke(manager,'admin_team_api.directory',dict(company=company))
for path in ('/rehab/01/01','/rehab/05/01','/rehab/08/01','/rehab/09/04','/rehab/10/02','/rehab/12/01'):
    with manager.open(BASE+path,timeout=30) as response:
        body=response.read()
        assert response.status==200 and 'login' not in response.url and b'frappe-csrf-token' in body, path
        checks.append(path)
sender=session('sender')
therapist=invoke(sender,'workbench_v15_api.bootstrap')
assert '02' not in therapist['capabilities']['workbench_modules']
invoke(sender,'workbench_v15_api.personal',dict(role='Rehab Therapist',day=day))
invoke(sender,'workbench_v15_api.failures',dict(company=company,department=dept),expected=403)
print(json.dumps(dict(authenticated_checks=len(checks))))
