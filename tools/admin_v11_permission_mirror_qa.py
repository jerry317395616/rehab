"""Exercise real native permission copying and failed-install recovery in QA."""
import copy,importlib.util
from pathlib import Path
from unittest.mock import patch
import frappe
ROOT=Path('/home/zyd/frappe/operations/rehab-discharge-20261102/admin-v11-candidate')
spec=importlib.util.spec_from_file_location('release_site',ROOT/'tools/admin_v11_site.py')
M=importlib.util.module_from_spec(spec);spec.loader.exec_module(M)
frappe.init('test_rehab_adminv11_20261106');frappe.connect();frappe.set_user('Administrator')
passed=0
def yes():
    global passed
    passed+=1
try:
    assert frappe.conf.db_name=='test_rehab_adminv11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    before=M.permission_rows();native=M.rows('DocPerm')
    from frappe.permissions import copy_perms
    parents={'Item Group','Healthcare Practitioner'}
    for parent in parents:
        frappe.db.delete('Custom DocPerm',{'parent':parent});copy_perms(parent)
    baseline=dict(permission_rows=[r for r in before if r['parent'] not in parents],standard_rows=native)
    copied=M.permission_rows()
    changes=M.validate_permissions(baseline,copied)
    assert changes and all(r['change']=='Exact native permission mirror' for r in changes);yes()
    for key in sorted(M.FLAGS|{'permlevel','if_owner','is_app_disabled','role'}):
        changed=copy.deepcopy(copied)
        row=next(r for r in changed if r['parent']=='Item Group' and r['role'] not in {'System Manager','Rehab System Administrator'})
        row[key]='Unexpected role' if key=='role' else (1 if not row.get(key) else 0)
        try:M.validate_permissions(baseline,changed)
        except AssertionError:yes()
        else:raise AssertionError('Changed permission was accepted: '+key)
    current=M.role_rows();original=[r for r in current if r['name'] not in M.NEW_ROLES]
    with patch.object(M,'role_rows',return_value=original):
        assert M.validate_roles(dict(roles=original),require_new=False)==[];yes()
        try:M.validate_roles(dict(roles=original))
        except AssertionError:yes()
        else:raise AssertionError('Completed installation accepted missing required roles')
    frappe.db.rollback();frappe.clear_cache()
    assert M.permission_rows()==before and M.role_rows()==current;yes()
    print('ADMIN_V11_NATIVE_PERMISSION_COPY_AND_RECOVERY_PASS '+str(passed),flush=True)
finally:frappe.db.rollback();frappe.destroy()
