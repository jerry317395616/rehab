"""Technical catalogue states for actual UI acceptance on the V11 test site."""
from pathlib import Path
from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch
import json,os,sys
ROOT=Path('/home/zyd/frappe/operations/rehab-v11-20261106')
sys.path.insert(0,str(ROOT/'candidate'));os.chdir('/home/zyd/frappe/rehab-bench/sites')
import frappe,rehab
from frappe.utils import now_datetime
assert Path(rehab.__file__).resolve().is_relative_to(ROOT/'candidate')
frappe.init('test_rehab_v11_20261106');frappe.connect()
assert frappe.conf.db_name=='test_rehab_v11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
from rehab import billing_v11_api as A,billing_v11_catalog as C,billing_v11_store as S
try:
    report=json.loads((ROOT/'v11-catalog-result.json').read_text());f=report['fixture'];frappe.set_user(f['editor'])
    frappe.local.session.data.csrf_token='isolated-v11-ui-catalogue'
    def command(action,data):return A.command(action,str(uuid4()),dict(company=f['company'],**data))
    initial=S.read(report['created']['mapping'])
    name=frappe.get_all(S.RECORD,filters={'root_record':initial.root_record,'status':'Published'},pluck='name',order_by='revision desc',limit_page_length=1)[0]
    latest=S.read(name);value=S.value(latest);tag=uuid4().hex[:8];start=now_datetime()+timedelta(hours=14)
    fields=dict(value,previous=latest.name,valid_from=str(start),valid_to='',reason='【演示】浏览器实际量映射验收 '+tag)
    draft=command('catalog.mapping_save',dict(fields,category='Rehab'))
    pending=command('catalog.mapping_save',dict(fields,category='Rehab',valid_from=str(start+timedelta(hours=1))))
    command('catalog.mapping_submit',dict(name=pending['name'],expected_modified=pending['modified'],reviewer=f['reviewer']))
    tcm=command('catalog.mapping_save',dict(fields,category='TCM',valid_from=str(start+timedelta(hours=2))))
    command('catalog.mapping_submit',dict(name=tcm['name'],expected_modified=tcm['modified'],reviewer=f['reviewer'],clinical_reviewer=f['clinical']))
    cat,row=C.catalog(value['catalog_record'])
    delta=dict(row,code='QA-UI-'+tag,source_version='QA-UI-VERSION-'+tag)
    payload=dict(source_system='【演示】隔离目录UI验收',source_receipt='QA-UI-RECEIPT-'+tag,version='QA-UI-'+tag,rows=[delta])
    with patch.object(C,'provider',return_value=lambda **_:payload):prepared=command('catalog.import_preview',{})
    result=dict(draft=draft['name'],pending=pending['name'],tcm=tcm['name'],prepared=prepared['name'],therapy_type=value['therapy_type'])
    frappe.db.commit();(ROOT/'v11-catalog-ui-seed.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result))
except Exception:
    frappe.db.rollback();raise
finally:frappe.destroy()
