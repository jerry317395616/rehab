"""Verify app-owned native read grants using users with only one professional role."""
import sys,os,json
from pathlib import Path
base=Path('/home/zyd/frappe/operations/rehab-v11-20261106');candidate=base/'candidate'
sys.path.insert(0,str(candidate));os.chdir('/home/zyd/frappe/rehab-bench/sites')
import frappe
frappe.init('test_rehab_v11_20261106');frappe.connect();frappe.set_user('Administrator')
assert Path(__file__).resolve().is_relative_to(candidate) and frappe.conf.pause_scheduler and frappe.conf.mute_emails
from rehab import billing_v11_install as I,billing_v11_api as A,billing_v11_policy as P
from rehab.protocol_permissions import fields_allowed
try:
    fixture=json.loads((base/'v11-fixture.json').read_text());company=fixture['company'];checks=[]
    prior={r.name:dict(r) for r in frappe.get_all('Custom DocPerm',fields=['*'],limit_page_length=0)}
    I.install();frappe.db.commit()
    current={r.name:dict(r) for r in frappe.get_all('Custom DocPerm',fields=['*'],limit_page_length=0)}
    assert all(current.get(name)==row for name,row in prior.items());checks.append('Installer preserves every pre-existing Custom DocPerm row')
    users={}
    for cap in ('billing','catalog','insurance','refund_review'):
        email='v11_pure_'+cap+'@example.invalid';role=sorted(P.ROLES[cap])[0]
        if not frappe.db.exists('User',email):frappe.get_doc(dict(doctype='User',email=email,first_name='【演示】纯专业岗 '+cap,enabled=1,user_type='System User',send_welcome_email=0)).insert(ignore_permissions=True)
        doc=frappe.get_doc('User',email);doc.set('roles',[dict(role=role)]);doc.save(ignore_permissions=True)
        if not frappe.db.exists('User Permission',{'user':email,'allow':'Company','for_value':company}):frappe.get_doc(dict(doctype='User Permission',user=email,allow='Company',for_value=company,apply_to_all_doctypes=1)).insert(ignore_permissions=True)
        users[cap]=email
    frappe.clear_cache();frappe.db.commit()
    for cap,email in users.items():
        frappe.set_user(email);frappe.local.session.data.csrf_token='isolated-v11-permission-only'
        role=sorted(P.ROLES[cap])[0];profiles=I.source_profiles()[role]
        assert 'QA V11 Native Source Reader' not in P.roles()
        assert not P.roles()&{'Rehab Manager','Rehab Physician','Rehab Therapist','Rehab Auditor','Rehab Clinical Reviewer','Rehab Nurse'}
        for dt,fields in profiles.items():assert fields_allowed(dt,set(fields)),(cap,dt,'missing native fields')
        assert not frappe.has_permission('Rehab Order','write') and not frappe.has_permission('Sales Invoice','write')
        result=A.bootstrap();assert result['capabilities']['billing_modules']==P.menus()
        options=A.options(company=company);assert options['capabilities'][cap]
        checks.append(cap+': only professional role; required source fields; no clinical/invoice write; scoped navigation and options')
        if cap=='billing':
            queue=A.queue('01',dict(company=company,view='candidates'))
            assert queue['rows'] and all(row['kind']=='Execution' and row['content']['signature_status']=='Not Configured' for row in queue['rows'])
            assert queue['stats']['failed']==0;checks.append('Pure billing role reads actual execution projections; unavailable CA stays blocked, not final failure')
        if cap=='catalog':assert result['capabilities']['billing_modules']==['03']
        if cap=='insurance':assert result['capabilities']['billing_modules']==['03','04']
    result=dict(checks=checks,count=len(checks),users=users);(base/'v11-permissions-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False,indent=2));frappe.db.commit()
finally:frappe.destroy()
