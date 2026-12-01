"""Native coding, service and practitioner links; no guessed license or payer policy."""
from rehab.function_access import business_functions
import frappe
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.protocol_api import checked
from rehab.patient_portal_rules import text
from rehab.knowledge_permissions import staff
from rehab.permissions import is_manager
from rehab.insurance_current import read_doc,source_visible,remember

FIELDS={
 'Company':{'name','default_currency'},
 'Insurance Payor':{'name','disabled','code_system'},
 'Therapy Type':{'name','item','disabled','is_billable'},
 'Item':{'name','disabled','is_sales_item'},
 'Code System':{'name','code_system','uri','disabled','version','status'},
 'Code Value':{'name','code_system','code_value','display','definition','official_url','version','status'},
 'Currency':{'name'},
 'UOM':{'name'},
 'Healthcare Practitioner':{'name','user_id','status'},
 'Medical Department':{'name'},
}


def no_generic_query(user=None):return '1=0'


def no_generic_permission(doc,ptype=None,user=None,**kwargs):return False


def deny(message='没有当前医保资料所需的机构、原生来源或字段权限。'):frappe.throw(message,frappe.PermissionError)


def review_user(user=None):
    user=user or frappe.session.user
    return bool(staff(user) and (is_manager(user) or 'Rehab Clinical Reviewer' in business_functions(user)))


def require_staff():
    if not staff() and not insurance_reader():deny()


def insurance_reader(user=None):
    # Read-only entry for explicitly assigned professional roles. Every caller
    # must still check source rows, company/patient scope and field permissions.
    from rehab.billing_v11_policy import can
    return can('insurance',user=user) or can('insurance_review',user=user)


def own_fields(dt,fields,user=None):
    user=user or frappe.session.user
    if user=='Administrator':return True
    levels=set(frappe.get_meta('Rehab Order').get_permlevel_access(permission_type='read',user=user));meta=frappe.get_meta(dt)
    return bool((staff(user) or insurance_reader(user)) and all(k in ('name','creation','modified','doctype') or (meta.get_field(k) and meta.get_field(k).permlevel in levels) for k in fields))


def native(dt,name,user=None):
    user=user or frappe.session.user;name=checked(text,name,'原生资料编号')
    if not fields_allowed(dt,FIELDS[dt],user) or not source_visible(dt,name,user):deny()
    doc=read_doc(dt,name)
    return remember(dt,{k:str(doc.get(k)) if doc.get(k) is not None else None for k in sorted(FIELDS[dt])})


def policy_sources(value,user=None,active=False):
    user=user or frappe.session.user;cache={}
    def read(dt,name):
        if (dt,name) not in cache:cache[dt,name]=native(dt,name,user)
        return cache[dt,name]
    read('Company',value['company']);payor=read('Insurance Payor',value['payor'])
    if active and payor['disabled']=='1':frappe.throw('原生医保支付方已停用。')
    for row in value['catalog']:
        therapy=read('Therapy Type',row['therapy_type']);item=read('Item',row['item_code']);system=read('Code System',row['code_system']);code=read('Code Value',row['code_value'])
        mapped = therapy['item'] == item['name']
        if not mapped:
            from rehab.charge_binding import assert_current_mapping
            plans = assert_current_mapping(value['company'],therapy['name'],item['name'],value.get('valid_from'))
            for plan in plans:cache[(plan.pop('doctype','Rehab Charge Scheme'),plan['name'])]=plan
            mapped = True
        if active:
            if not mapped or therapy['disabled']=='1' or therapy['is_billable']!='1' or item['disabled']=='1' or item['is_sales_item']!='1':frappe.throw('须核对原生可计费康复项目与收费物料的一致、有效映射。')
            if system['disabled']=='1' or code['code_system']!=system['name'] or not code['code_value']:frappe.throw('须核对标准编码所属系统及其当前可用状态。')
            if payor['code_system'] and payor['code_system']!=system['name']:frappe.throw('标准编码系统与原生支付方登记系统不一致。')
        if value['schema']=='rehab-insurance-policy-v2':read('UOM',row['source_uom'])
    for rule in value['rules']:
        if rule['kind']=='department':
            for name in rule['params']['departments']:read('Medical Department',name)
        if rule['kind']=='max_amount':read('Currency',rule['params']['currency'])
    result={dt:[v for (kind,name),v in sorted(cache.items()) if kind==dt] for dt in sorted({k[0] for k in cache})}
    if value['schema']=='rehab-insurance-policy-v2':
        for name in value['excluded_items']:read('Item',name)
        result={dt:[v for (kind,name),v in sorted(cache.items()) if kind==dt] for dt in sorted({k[0] for k in cache})}
        from rehab.insurance_current import read_all
        from rehab.patient_portal_rules import digest
        matches=read_all('Therapy Type',filters={'item':['in',value['excluded_items']]},fields=['name','item'],order_by='name',limit_page_length=10001) if value['excluded_items'] else []
        if len(matches)>10000:frappe.throw('非康复费用排除依据超出完整在线核对范围。')
        if active and matches:frappe.throw('拟排除物料仍关联原生治疗项目，不能当作非康复费用排除。')
        # Only an internal predicate digest is sealed; hidden unrelated therapy
        # master names are never projected through the policy response.
        result['excluded_therapy_predicate']=digest(matches)
    return result


def credential_sources(value,user=None,active=False):
    user=user or frappe.session.user;company=native('Company',value['company'],user);p=native('Healthcare Practitioner',value['practitioner'],user)
    if not p['user_id']:frappe.throw('原生医务人员尚未关联可核对的系统账号。')
    # Account eligibility is an internal authorization predicate. The API never
    # projects User profile fields or the raw source snapshot to the caller.
    from rehab.insurance_current import using_current,read_all
    rows=frappe.db.sql('select name,enabled,user_type from tabUser where name=%s lock in share mode',(p['user_id'],),as_dict=True) if using_current() else []
    record=rows[0] if rows else None if using_current() else frappe.db.get_value('User',p['user_id'],['name','enabled','user_type'],as_dict=True)
    if not record:frappe.throw('所关联的原生系统账号不存在。')
    person={k:str(record[k]) if record[k] is not None else None for k in ('name','enabled','user_type')}
    if active:
        if p['status']!='Active' or person['enabled']!='1' or person['user_type']!='System User':frappe.throw('须核对仍启用的原生医务人员及独立系统账号。')
        matches=read_all('Healthcare Practitioner',filters={'user_id':person['name'],'status':'Active'},pluck='name',limit_page_length=2)
        if matches!=[p['name']]:frappe.throw('医务人员与系统账号关联不唯一，不能完成资质核验。')
    return {'Company':[company],'Healthcare Practitioner':[p],'User':[person]}
