"""Explicit isolated QA users and read-only source grants; no clinical writes."""
import json
import secrets
from pathlib import Path
import frappe

def source_permissions():
    assert frappe.local.site=='test_rehab_v11_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from frappe.permissions import add_permission
    from rehab import insurance_sources,insurance_history_sources,insurance_case_sources,insurance_coverage_sources
    source_role='QA V11 Native Source Reader';needed={}
    for module in (insurance_sources,insurance_history_sources,insurance_case_sources,insurance_coverage_sources):
        for dt,fields in module.FIELDS.items():needed.setdefault(dt,set()).update(fields)
    needed['Rehab Order'].update({'patient_encounter','care_setting','clinical_department','funding_mode','insurance_case','order_digest','status'})
    needed.setdefault('Rehab Treatment Execution',set()).update({'name','patient','company','rehab_order','encounter_key','amount','unit','actor','end_request_digest','episode','treatment_task','status','actual_start','actual_end'})
    needed.setdefault('Patient Encounter',set()).add('medical_department')
    needed.setdefault('Patient',set()).update({'patient_name','name'})
    grants=[]
    for dt,fields in needed.items():
        if dt=='Sales Invoice Item':continue
        meta=frappe.get_meta(dt);levels={0}|{meta.get_field(k).permlevel or 0 for k in fields if meta.get_field(k)}
        for level in levels:
            if not frappe.db.exists('Custom DocPerm',{'parent':dt,'role':source_role,'permlevel':level}):add_permission(dt,source_role,level,'read');grants.append([dt,level])
    frappe.clear_cache();frappe.db.commit();return grants

def run(company):
    assert frappe.local.site=='test_rehab_v11_20261106'
    assert str(frappe.conf.db_name).startswith('test_')
    assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab.billing_v11_install import install
    from rehab.billing_v11_policy import ROLES
    from frappe.permissions import add_permission
    from frappe.utils.password import update_password
    from rehab import insurance_sources,insurance_history_sources,insurance_case_sources,insurance_coverage_sources
    frappe.set_user('Administrator');install()
    assert frappe.db.exists('Company',company)
    source_role='QA V11 Native Source Reader'
    if not frappe.db.exists('Role',source_role):frappe.get_doc(dict(doctype='Role',role_name=source_role,desk_access=1)).insert(ignore_permissions=True)
    doctypes={'Company','Patient','Patient Encounter','Inpatient Record','Medical Department','Rehab Order','Rehab Treatment Task','Rehab Treatment Execution','Rehab Patient Episode','Therapy Session','Rehab Clinical Record','Rehab Nursing Task','Sales Invoice','Item','Therapy Type','UOM','Currency','Healthcare Practitioner','Code System','Code Value','Customer'}
    for module in (insurance_sources,insurance_history_sources,insurance_case_sources,insurance_coverage_sources):doctypes.update(module.FIELDS)
    doctypes.discard('Sales Invoice Item')
    for dt in sorted(doctypes):
        if not frappe.db.exists('DocType',dt):continue
        if not frappe.db.exists('Custom DocPerm',{'parent':dt,'role':source_role,'permlevel':0}):add_permission(dt,source_role,0,'read')
    source_permissions();users={};credentials={}
    labels={**{cap:sorted(roles)[0] for cap,roles in ROLES.items() if cap!='report'},'reconcile_second':'Rehab Reconciliation Supervisor','outsider':'Rehab Billing Clerk','setup_reviewer':'Rehab Manager'}
    for label,role in labels.items():
        email='v11_'+label+'@example.invalid'
        if not frappe.db.exists('User',email):
            doc=frappe.get_doc(dict(doctype='User',email=email,first_name='【演示】V11 '+label,enabled=1,user_type='System User',send_welcome_email=0)).insert(ignore_permissions=True)
        else:doc=frappe.get_doc('User',email)
        doc.add_roles(source_role,role,*(['Rehab Clinical Reviewer'] if label=='catalog_clinical' else []))
        if not frappe.db.exists('User Permission',{'user':email,'allow':'Company','for_value':company}):
            frappe.get_doc(dict(doctype='User Permission',user=email,allow='Company',for_value=company,apply_to_all_doctypes=1)).insert(ignore_permissions=True)
        password=secrets.token_urlsafe(24);update_password(email,password,logout_all_sessions=True)
        users[label]=email;credentials[label]=dict(user=email,password=password)
    frappe.clear_cache();frappe.db.commit()
    result=dict(company=company,users=users,source_role=source_role,
        tasks=frappe.get_all('Rehab Treatment Task',filters={'company':company},fields=['name','patient','rehab_order','therapy_type','department','status'],order_by='modified desc',limit_page_length=30),
        policies=frappe.get_all('Rehab Insurance Policy',filters={'company':company},fields=['name','status'],limit_page_length=30))
    target=Path('/home/zyd/frappe/operations/rehab-v11-20261106')
    (target/'v11-fixture.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    secret=target/'v11-ui-credentials.json';secret.write_text(json.dumps(dict(company=company,users=credentials),ensure_ascii=False,indent=2));secret.chmod(0o600)
    print(json.dumps(result,ensure_ascii=False,indent=2));return result
