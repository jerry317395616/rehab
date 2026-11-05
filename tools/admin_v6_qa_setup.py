"""Apply only app-owned administration models to the isolated QA site."""
import json
import os
from pathlib import Path
import secrets
import frappe
import rehab

SITE='test_rehab_outday_20261101'
OPS=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
PREFIX='QA-V6-ADMIN-20261105-'
assert Path(rehab.__file__).resolve().is_relative_to(OPS/'v6-candidate')
frappe.init(SITE);frappe.connect();frappe.set_user('Administrator')
try:
    assert frappe.conf.db_name==SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    for dt in ('rehab_admin_record','rehab_admin_event','rehab_admin_command'):frappe.reload_doc('rehab','doctype',dt,force=True)
    from rehab.admin_install import setup
    setup()
    path=OPS/'v6-admin-fixture.json'
    fixture=json.loads(path.read_text()) if path.exists() else dict(prefix=PREFIX,users={})
    assert fixture['prefix']==PREFIX
    cases={
      'admin':('系统管理员',['System Manager','Rehab Manager']),
      'reviewer':('审核管理员',['System Manager','Rehab Manager']),
      'doctor':('临床审核医师',['Rehab Clinical Reviewer','Rehab Physician','Rehab Manager']),
      'security':('安全复核员',['Rehab Security Reviewer','Rehab Manager']),
      'ordinary':('康复治疗师',['Rehab Therapist']),
      'responsible':('整改责任人',['Rehab Security Responsible']),
    }
    for key,(label,roles) in cases.items():
        email=f'qa_v6_admin_20261105_{key}@example.invalid'
        password=fixture['users'].get(key,{}).get('password') or secrets.token_urlsafe(30)
        if not frappe.db.exists('User',email):
            d=frappe.get_doc(dict(doctype='User',email=email,first_name='【演示】'+label,enabled=1,user_type='System User',send_welcome_email=0,roles=[dict(role=r) for r in roles]));d.insert(ignore_permissions=True)
        else:
            d=frappe.get_doc('User',email);assert d.first_name=='【演示】'+label
            if not d.enabled:d.enabled=1;d.save(ignore_permissions=True)
        from frappe.utils.password import update_password
        update_password(email,password,logout_all_sessions=True)
        fixture['users'][key]=dict(user=email,password=password,label='【演示】'+label)
    fixture['company']=frappe.db.get_value('Company',{},'name')
    fixture['department']=frappe.db.get_value('Medical Department',{},'name')
    os.umask(0o077);path.write_text(json.dumps(fixture,ensure_ascii=False));path.chmod(0o600)
    frappe.db.commit();frappe.clear_cache();print('V6_ADMIN_QA_MODELS_AND_6_SCOPED_TEST_ACCOUNTS_READY')
finally:frappe.db.rollback();frappe.destroy()
