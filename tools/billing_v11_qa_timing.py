"""Read-only authorized response timing and SQL count, with/without local cache."""
import sys,os,json
from pathlib import Path
from time import perf_counter
from contextlib import nullcontext
from unittest.mock import patch
base=Path('/home/zyd/frappe/operations/rehab-v11-20261106');candidate=base/'candidate'
sys.path.insert(0,str(candidate));os.chdir('/home/zyd/frappe/rehab-bench/sites')
import frappe
frappe.init('test_rehab_v11_20261106');frappe.connect()
assert Path(__file__).resolve().is_relative_to(candidate) and frappe.conf.pause_scheduler and frappe.conf.mute_emails
from rehab import billing_v11_api as A,billing_v11_readcache as C
try:
    fixture=json.loads((base/'v11-finance-ui-fixture.json').read_text());frappe.set_user(fixture['users']['billing']);frappe.local.session.data.csrf_token='isolated-v11-timing-only'
    measurements=[]
    for enabled in (True,False):
        for label,read in [('detail',lambda:A.detail('01',fixture['records']['posted'])),('queue',lambda:A.queue('01',dict(company=fixture['company'],view='candidates'))),('projection',lambda:A.preview('01','billing.source',dict(fee=fixture['records']['posted'])))]:
            with (nullcontext() if enabled else patch.object(C,'request',return_value=nullcontext())):
                with patch.object(frappe.db,'sql',wraps=frappe.db.sql) as sql:
                    start=perf_counter();result=read();seconds=perf_counter()-start;queries=sql.call_count
            value=dict(endpoint=label,cached=enabled,seconds=round(seconds,3),sql_queries=queries);measurements.append(value);print(json.dumps(value),flush=True)
    (base/'v11-read-timing.json').write_text(json.dumps(measurements,indent=2))
finally:frappe.destroy()
