"""Isolated candidate runner; no production site or clinical data changes."""
from pathlib import Path
import json,os,sys

ROOT=Path('/home/zyd/frappe/operations/rehab-v11-20261106')
BENCH=Path('/home/zyd/frappe/rehab-bench')
sys.path.insert(0,str(ROOT/'candidate'))
os.chdir(BENCH/'sites')
import frappe,rehab

assert Path(rehab.__file__).resolve().is_relative_to(ROOT/'candidate')
frappe.init('test_rehab_v11_20261106');frappe.connect();frappe.set_user('Administrator')
assert frappe.conf.db_name=='test_rehab_v11_20261106'
assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
try:
    fixture=json.loads((ROOT/'v11-fixture.json').read_text())
    from rehab import billing_v11_store as S
    existing={S.value(d).get('therapy_type') for d in (frappe.get_doc(S.RECORD,n) for n in frappe.get_all(S.RECORD,filters={'kind':'Mapping'},pluck='name'))}
    therapy=None
    for name in frappe.get_all('Therapy Type',pluck='name',order_by='modified desc',limit_page_length=1000):
        candidate=frappe.get_doc('Therapy Type',name)
        if candidate.name in existing or candidate.disabled or not candidate.is_billable or not candidate.item:continue
        item=frappe.get_doc('Item',candidate.item)
        if not item.disabled and item.is_sales_item and item.stock_uom:
            therapy=candidate;break
    assert therapy,'No unused authorized native billable therapy type available'
    context=dict(company=fixture['company'],therapy_type=therapy.name,unit=item.stock_uom,
        currency=frappe.db.get_value('Company',fixture['company'],'default_currency'),
        editor=fixture['users']['catalog'],reviewer=fixture['users']['catalog_review'],clinical=fixture['users']['catalog_clinical'])
    from tools.billing_v11_qa_catalog import run
    result=run(context)
    frappe.db.commit()
    result['fixture']=context
    (ROOT/'v11-catalog-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False,indent=2))
except Exception:
    frappe.db.rollback()
    raise
finally:
    frappe.destroy()
