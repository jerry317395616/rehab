"""Add app-private evidence and unassigned professional roles; retain hospital grants."""
import frappe
import json
from rehab.billing_v11_policy import ALL,ROLES

def source_profiles():
    master={'Company':{'name','default_currency'},'Medical Department':{'name'},'Item':{'name','disabled','is_sales_item'},'Therapy Type':{'name','item','disabled','is_billable'},'Currency':{'name'},'UOM':{'name'}}
    finance={**master,'Patient':{'name','patient_name'},'Patient Encounter':{'patient','company','medical_department'},'Inpatient Record':{'patient','company','medical_department'},
        'Rehab Order':{'patient','company','therapy_type','status','order_digest','inpatient_record','patient_encounter','care_setting'},
        'Rehab Treatment Task':{'patient','company','department','rehab_order','therapy_type','status','therapy_session','starts_at','ends_at'},
        'Rehab Treatment Execution':{'treatment_task','patient','company','rehab_order','encounter_key','status','actual_start','actual_end','amount','unit','actor','end_request_digest','episode'},
        'Rehab Patient Episode':{'patient','company','encounter_key'},'Therapy Session':{'docstatus','patient','company','rehab_order','rehab_treatment_task'}}
    insurance={}
    from rehab import insurance_sources,insurance_history_sources,insurance_case_sources,insurance_coverage_sources
    for module in (insurance_sources,insurance_history_sources,insurance_case_sources,insurance_coverage_sources):
        for dt,fields in module.FIELDS.items():insurance.setdefault(dt,set()).update(fields)
    insurance['Rehab Order'].update({'patient_encounter','care_setting','clinical_department','order_digest','status'})
    insurance['Patient Encounter'].add('medical_department');insurance['Patient'].add('patient_name')
    insurance['Rehab Nursing Task'].update({'rehab_order','department'})
    # Child fields are read through the already authorized Sales Invoice parent.
    insurance.pop('Sales Invoice Item',None)
    profiles={}
    for cap,roles in ROLES.items():
        if cap=='report':continue  # Never alter the pre-existing Rehab Auditor role.
        fields=insurance if cap.startswith('insurance') else master if cap.startswith('catalog') else finance
        for role in roles:profiles[role]=fields
    return profiles

def source_permissions():
    """Only new-role native read grants; hospital custom rows are never updated."""
    from frappe.permissions import add_permission
    key='rehab_v11_source_permission_manifest'
    prior=json.loads(frappe.db.get_global(key) or '{}');owned=prior.get('owned',[])
    result=dict(added=[],preserved=[],missing=[],baseline_copies=[])
    before={r.name:dict(r) for r in frappe.get_all('Custom DocPerm',fields=['*'],limit_page_length=0)}
    for role,doctypes in source_profiles().items():
        for dt,fields in doctypes.items():
            if not frappe.db.exists('DocType',dt):result['missing'].append(dict(role=role,doctype=dt));continue
            existing=frappe.get_all('Custom DocPerm',filters={'parent':dt,'role':role},fields=['name','permlevel','read','select'],limit_page_length=0)
            if existing:
                result['preserved'].append(dict(role=role,doctype=dt,permissions=[dict(row) for row in existing]));continue
            meta=frappe.get_meta(dt);levels={0}|{meta.get_field(field).permlevel or 0 for field in fields if meta.get_field(field)}
            for level in sorted(levels):
                add_permission(dt,role,level,'read')
                name=frappe.db.get_value('Custom DocPerm',{'parent':dt,'role':role,'permlevel':level},'name')
                if not name:frappe.throw('专业来源只读权限未成功建立，请核对安装结果。')
                if name in before:frappe.throw('安装过程中发现既有权限冲突，未覆盖医院配置。')
                if level==0:frappe.db.set_value('Custom DocPerm',name,'select',1,update_modified=False)
                row=dict(name=name,role=role,doctype=dt,permlevel=level,read=1,select=int(level==0));result['added'].append(row);owned.append(row)
    after={r.name:dict(r) for r in frappe.get_all('Custom DocPerm',fields=['*'],limit_page_length=0)}
    if any(after.get(name)!=row for name,row in before.items()):frappe.throw('检测到既有医院权限发生变化，须回滚安装。')
    added_ids={r['name'] for r in result['added']}
    result['baseline_copies']=[name for name in set(after)-set(before)-added_ids]
    frappe.db.set_global(key,json.dumps(dict(owned=owned),ensure_ascii=False))
    frappe.db.set_global('rehab_v11_source_permission_last_result',json.dumps(result,ensure_ascii=False))
    frappe.clear_cache();return result

def install():
    for name in sorted(ALL):
        if not frappe.db.exists('Role',name):frappe.get_doc(dict(doctype='Role',role_name=name,desk_access=1)).insert(ignore_permissions=True)
    source_permissions()
    record='Rehab Billing Workspace';event=record+' Event';op=record+' Operation'
    if not all(frappe.db.table_exists(dt) for dt in (record,event,op)):return
    frappe.db.add_unique(record,['identity_key'],'rehab_billing_identity_unique')
    frappe.db.add_unique(record,['root_record','revision'],'rehab_billing_version_unique')
    frappe.db.add_unique(op,['actor','request_id'],'rehab_billing_request_unique')
    for dt,fields,name in [(record,['kind','company','department','status'],'rehab_billing_scope'),
        (record,['source_doctype','source_name','kind'],'rehab_billing_source'),
        # Outbox/refund current reads often have no source_doctype filter. A
        # matching prefix avoids scanning and locking unrelated request ranges.
        (record,['kind','source_name'],'rehab_billing_kind_source'),
        (record,['company','patient','encounter_key','kind'],'rehab_billing_visit'),
        (event,['record','creation'],'rehab_billing_history')]:frappe.db.add_index(dt,fields,name)
