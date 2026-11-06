"""Single-site wrapper, saving full real transaction acceptance evidence."""
import sys,os,json
from pathlib import Path
base=Path('/home/zyd/frappe/operations/rehab-v11-20261106');candidate=base/'candidate'
sys.path.insert(0,str(candidate));os.chdir('/home/zyd/frappe/rehab-bench/sites')
import frappe
frappe.init('test_rehab_v11_20261106');frappe.connect();frappe.set_user('Administrator')
assert Path(__file__).resolve().is_relative_to(candidate)
from tools.billing_v11_qa_finance import run
fixture=json.loads((base/'v11-fixture.json').read_text())
try:
    result=run(fixture['company'],users=fixture['users'])
    (base/'v11-finance-qa-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
finally:frappe.destroy()
