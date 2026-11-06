"""Revoked background authors fail visibly without consuming a new source scope."""
import json
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import frappe,rehab
from frappe.utils import nowdate,add_days
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();user=None
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler
    from rehab import document_v10_api as A,document_v10_store as S,document_v10_metrics as M
    frappe.set_user('Administrator');made=json.loads((O/'v10-quality-results.json').read_text())['created'];original=S.read(made['rule']);data=S.value(original)
    suffix=uuid4().hex[:8];user='qa_v10_job_'+suffix+'@example.invalid'
    roles=['Rehab Physician','Rehab Manager','Healthcare User','System Manager']
    frappe.get_doc(dict(doctype='User',email=user,first_name='【演示】后台恢复验收 '+suffix,enabled=1,user_type='System User',send_welcome_email=0,roles=[dict(role=r) for r in roles if frappe.db.exists('Role',r)])).insert(ignore_permissions=True);frappe.db.commit();frappe.set_user(user)
    cmd=lambda action,data:A.command(action,str(uuid4()),data)
    r=cmd('metric_save',dict(data,company=original.company,title='【演示】后台恢复规则 '+suffix,rule_code='QC-JOB-'+suffix))
    with patch('frappe.enqueue',return_value={}):trial=cmd('metric_trial',dict(name=r['name'],expected_modified=r['modified'],starts_on=add_days(nowdate(),-1),ends_on=nowdate()))['name']
    frappe.db.commit();frappe.set_user('Administrator');frappe.db.set_value('User',user,'enabled',0);frappe.db.commit();frappe.clear_cache(user=user)
    M.calculate_job(trial);frappe.set_user('Administrator')
    row=frappe.get_doc(S.RECORD,trial);assert row.status=='Failed';assert '授权' in S.value(row)['error'];frozen=S.value(row)['candidates']
    print('PASS disabled background author records explicit failed state',flush=True)
    frappe.db.set_value('User',user,'enabled',1);frappe.db.commit();frappe.clear_cache(user=user)
    M.calculate_job(trial);frappe.set_user('Administrator');row=frappe.get_doc(S.RECORD,trial)
    assert row.status in ('Succeeded','Partial') and S.value(row)['candidates']==frozen
    print('PASS retry keeps the original candidate scope after authority recovery',flush=True)
    (O/'v10-quality-recovery-results.json').write_text(json.dumps(dict(checks=['revoked background author fails visibly','retry keeps original frozen scope'],failures=[])));print('RESULT 2 passed 0 failed',flush=True)
finally:
    frappe.db.rollback()
    if user:frappe.set_user('Administrator');frappe.db.set_value('User',user,'enabled',1);frappe.db.commit();frappe.clear_cache(user=user)
    frappe.destroy()
