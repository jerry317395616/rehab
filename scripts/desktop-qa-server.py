"""Fixed QA site with this candidate's console assets and native application logos."""
import os
from pathlib import Path
import sys

candidate = Path(sys.argv[1]).resolve()
bench = Path('/home/zyd/frappe/rehab-bench')
os.chdir(bench / 'sites')
sys.path.insert(0, str(candidate))
import rehab
assert Path(rehab.__file__).resolve().is_relative_to(candidate)
from frappe.app import application
from werkzeug.middleware.shared_data import SharedDataMiddleware
from werkzeug.serving import run_simple

static = SharedDataMiddleware(application, {
    '/assets/rehab/console': str(candidate / 'rehab/public/console'),
    '/assets': str(bench / 'sites/assets'),
})

def qa(environ, start_response):
    environ['HTTP_X_FRAPPE_SITE_NAME'] = 'test_rehab_adminv11_20261106'
    environ.pop('HTTP_X_FORWARDED_PROTO', None)
    return static(environ, start_response)

run_simple('127.0.0.1', 18129, qa, threaded=True, use_reloader=False)
