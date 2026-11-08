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


def application(environ,start_response):
    if environ.get('HTTP_HOST') not in ('127.0.0.1:18124','localhost:18124'):return Response('QA host only',status=400)(environ,start_response)
    environ.pop('HTTP_X_FRAPPE_SITE_NAME',None)
    return assets(environ,start_response)
