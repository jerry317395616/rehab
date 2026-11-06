"""Real internal quality notification visibility and source revocation checks."""
import json
from pathlib import Path
from uuid import uuid4
import frappe,rehab
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();checks=[];reviewer=None
def switch(user):frappe.set_user(user);frappe.local.session.data.csrf_token='v10-notice-qa'
def check(label,value):
    assert value,label
    checks.append(label);print('PASS',label,flush=True)
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler
    from rehab import document_v10_store as S,patient_v7_api as V
    made=json.loads((O/'v10-quality-results.json').read_text())['created'];switch('Administrator');batch=S.read(made['batch']);before=batch.content_digest
    warning=S.value(batch)['results'][0]['warning'];notice=warning['delivery']['name'];reviewer=warning['recipient']
    switch(reviewer);visible=V.my_notices()['rows'];check('real quality alert appears in recipient notice list',any(row['name']==notice for row in visible))
    V.read_notice(notice);frappe.db.commit();check('notification read does not alter clinical check snapshot',S.read(batch.name).content_digest==before)
    switch('Administrator');frappe.get_doc('User',reviewer).remove_roles('Rehab Auditor');frappe.db.commit();frappe.clear_cache(user=reviewer);switch(reviewer)
    check('revoked source access hides previously registered alert',not any(row['name']==notice for row in V.my_notices()['rows']))
    switch('Administrator');frappe.get_doc('User',reviewer).add_roles('Rehab Auditor');frappe.db.commit();frappe.clear_cache(user=reviewer)
    check('another user cannot mark recipient alert read',frappe.db.get_value('Notification Log',notice,'for_user')!=frappe.session.user)
    try:V.read_notice(notice)
    except frappe.PermissionError:frappe.clear_messages();check('server rejects another user reading the notice',True)
    else:raise AssertionError('Cross-user notice read unexpectedly succeeded')
    (O/'v10-quality-notices-results.json').write_text(json.dumps(dict(checks=checks,failures=[]),ensure_ascii=False));print('RESULT',len(checks),'passed 0 failed',flush=True)
finally:
    frappe.db.rollback()
    if reviewer:
        switch('Administrator');frappe.get_doc('User',reviewer).add_roles('Rehab Auditor');frappe.db.commit();frappe.clear_cache(user=reviewer)
    frappe.destroy()
