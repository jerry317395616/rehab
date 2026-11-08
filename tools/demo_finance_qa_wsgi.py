"""Loopback-only HTTP QA against the existing isolated administration site."""
import json
from pathlib import Path
from werkzeug.middleware.shared_data import SharedDataMiddleware
from werkzeug.wrappers import Response
import frappe.app,rehab

SITE='test_rehab_adminv11_20261106'
SITES=Path('/home/zyd/frappe/rehab-bench/sites')
ROOT=Path(__file__).resolve().parents[1]
config=json.loads((SITES/SITE/'site_config.json').read_text())
assert config['db_name']==SITE and config.get('pause_scheduler')==1 and config.get('mute_emails')==1
assert Path(rehab.__file__).resolve().is_relative_to(ROOT)
frappe.app._site=SITE;frappe.app._sites_path=str(SITES)
assets=SharedDataMiddleware(frappe.app.application,{'/assets/rehab':str(ROOT/'rehab/public'),'/assets':str(SITES/'assets'),'/files':str(SITES/SITE/'public/files')},cache=False)


def site_application(environ,start_response):
    if environ.get('HTTP_HOST') not in ('127.0.0.1:18124','localhost:18124'):return Response('QA host only',status=400)(environ,start_response)
    environ.pop('HTTP_X_FRAPPE_SITE_NAME',None)
    return assets(environ,start_response)


def application(environ,start_response):
    import gzip
    state={};chunks=[]
    def capture(status,headers,exc_info=None):state.update(status=status,headers=headers,exc_info=exc_info);return chunks.append
    result=site_application(environ,capture)
    try:chunks.extend(result)
    finally:
        if hasattr(result,'close'):result.close()
    body=b''.join(chunks);headers=state['headers'];values={k.lower():v for k,v in headers}
    kind=values.get('content-type','')
    if state['status'].startswith('200') and len(body)>=512 and 'gzip' in environ.get('HTTP_ACCEPT_ENCODING','') and 'content-encoding' not in values and (kind.startswith('text/') or any(t in kind for t in ('javascript','json','svg','xml'))):
        body=gzip.compress(body,compresslevel=5);headers=[(k,v) for k,v in headers if k.lower() not in ('content-length','vary')]
        headers.extend([('Content-Length',str(len(body))),('Content-Encoding','gzip'),('Vary',', '.join(filter(None,[values.get('vary'),'Accept-Encoding'])))])
    start_response(state['status'],headers,state.get('exc_info'));return [body]
