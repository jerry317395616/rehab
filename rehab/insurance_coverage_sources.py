"""Native approved coverage identity, exact live counters, and current directory mapping."""
import json
import frappe
from rehab.protocol_api import checked
from rehab.protocol_permissions import fields_allowed
from rehab.assessment_api import _visible_link
from rehab.patient_portal_rules import text,digest
from rehab.insurance_sources import native,own_fields,deny
from rehab.insurance_case_rules import CASE,normalize_case
from rehab.insurance_case_sources import case_sources,resolve_case,get_scope,directory
from rehab.insurance_rules import day
from rehab.insurance_coverage_rules import balance,decimal
from rehab.insurance_current import using_current,read_doc,remember

NUMBERS={'qty','qty_invoiced','price_list_rate','discount','coverage','discount_amount','amount','coverage_amount','patient_payable','coverage_amount_invoiced','approved_amount','paid_amount'}
FIELDS={
 'Patient Insurance Coverage':{'name','docstatus','patient','company','insurance_policy','insurance_payor','insurance_plan','item_code','status','posting_date','coverage_validity_end_date','template_dt','template_dn','item_eligibility','code_system','code_value','mode_of_approval','price_list'}|NUMBERS,
 'Item Insurance Eligibility':{'name','is_active','eligibility_for','item_code','template_dt','template_dn','insurance_plan','code_system','code_value','valid_from','valid_till','mode_of_approval','coverage','discount'},
 'Item':{'name','stock_uom','disabled','is_sales_item'},
 'Price List':{'name','currency','enabled','selling'},
 'UOM':{'name','must_be_whole_number'},
}
PARENT_FIELDS={'name','company','patient','family','status','content_json','content_digest','source_digest','insurance_policy','contract','scope','reference','episode_type','episode','mode','valid_from','valid_to','reviewed_at','reviewed_by'}
MUTABLE={'status','qty_invoiced','coverage_amount_invoiced','approved_amount','paid_amount'}


def visible_current(dt,name,user=None):
    user=user or frappe.session.user
    try:
        q=frappe.get_list(dt,filters={'name':name},fields=['name'],user=user,run=False,limit_page_length=1)
        exclusive=dt in ('Sales Invoice','Patient Insurance Coverage')
        rows=q.for_update(nowait=True).run(as_dict=True) if exclusive else frappe.db.sql(q.get_sql()+' lock in share mode',as_dict=True)
        if not rows:return False
        if exclusive:doc=frappe.get_doc(dt,name,for_update=True)
        else:
            data=frappe.db.sql(f'select * from `tab{dt}` where name=%s lock in share mode',(name,),as_dict=True)
            if not data:return False
            doc=frappe.get_doc(dict(doctype=dt,**data[0]))
            for df in frappe.get_meta(dt).get_table_fields():
                children=frappe.db.sql(f'select * from `tab{df.options}` where parent=%s and parenttype=%s and parentfield=%s order by idx lock in share mode',(name,dt,df.fieldname),as_dict=True)
                doc.set(df.fieldname,children)
        return bool(frappe.has_permission(dt,'read',doc=doc,user=user))
    except frappe.PermissionError:return False


def read_native(dt,name,user=None,current=False):
    current=current or using_current()
    user=user or frappe.session.user;name=checked(text,name,'原生项目保障资料编号')
    if dt not in FIELDS or not fields_allowed(dt,FIELDS[dt],user) or not (visible_current(dt,name,user) if current else _visible_link(dt,name,user)):deny('没有当前项目保障资料及全部所需字段的读取权限。')
    # No ORM float conversion is permitted for native quantity/money evidence.
    select=','.join(('cast(`'+k+'` as char)' if k in NUMBERS else '`'+k+'`')+' as `'+k+'`' for k in sorted(FIELDS[dt]))
    suffix=(' for update nowait' if dt=='Patient Insurance Coverage' else ' lock in share mode') if current else ''
    rows=frappe.db.sql(f'select {select} from `tab{dt}` where name=%s'+suffix,(name,),as_dict=True)
    if not rows:deny()
    return remember(dt,{k:str(v) if v is not None else None for k,v in rows[0].items()})


def parent(value,user=None,active=False,service_on=None):
    user=user or frappe.session.user
    if not own_fields(CASE,PARENT_FIELDS,user):deny()
    d=read_doc(CASE,value['insurance_case']);c=checked(normalize_case,d.content_json)
    if digest(c)!=d.content_digest or (d.company,d.patient)!=(value['company'],value['patient']) or (c['company'],c['patient'])!=(value['company'],value['patient']):frappe.throw('项目保障关联与原始资费分类不一致。')
    sources=case_sources(c,user,active,service_on or value['valid_from'])
    if c['mode']!='Insured':frappe.throw('只有医保资费分类可以登记项目保障关联。')
    if day(value['valid_from'])<day(c['valid_from']) or day(value['valid_to'])>day(c['valid_to']):frappe.throw('项目保障关联期间超出本次资费分类期间。')
    if active:
        if d.status!='Verified' or not d.reviewed_at:frappe.throw('须先完成本次资费分类的独立核对。')
        current,policy=resolve_case(d.company,d.patient,c['episode_type'],c['episode'],service_on or value['valid_from'],user)
        if current.name!=d.name or digest(sources)!=d.source_digest:frappe.throw('所选资费分类不是实际服务日的有效已核对版本。')
    else:policy=None
    identity=dict(name=d.name,company=d.company,patient=d.patient,family=d.family,status=d.status,content_digest=d.content_digest,current_source_digest=digest(sources))
    return d,c,sources,identity,policy


def collect(value,user=None,active=False,service_on=None):
    user=user or frappe.session.user
    d,c,case_source,identity,policy=parent(value,user,active,service_on)
    therapy=native('Therapy Type',value['therapy_type'],user)
    coverage=read_native('Patient Insurance Coverage',value['coverage'],user)
    item=read_native('Item',coverage['item_code'],user)
    if therapy['item'] != item['name']:
        from rehab.charge_binding import assert_current_mapping
        assert_current_mapping(value['company'],therapy['name'],item['name'],service_on or value['valid_from'])
    uom=read_native('UOM',value['billing_uom'],user);native('Currency',value['currency'],user)
    if item['stock_uom']!=uom['name']:frappe.throw('须明确使用原生项目的基本计量单位，不能猜测保障数量换算。')
    coverage=read_native('Patient Insurance Coverage',value['coverage'],user)
    if (coverage['patient'],coverage['company'],coverage['insurance_policy'],coverage['insurance_payor'],coverage['item_code'])!=(value['patient'],value['company'],c['insurance_policy'],case_source['payor']['name'],item['name']):frappe.throw('原生保障单的患者、机构、保单、支付方或收费项目不一致。')
    if coverage['template_dt'] or coverage['template_dn']:
        if (coverage['template_dt'],coverage['template_dn'])!=('Therapy Type',therapy['name']):frappe.throw('不能将其他服务模板的保障单用于本次康复项目。')
    if (coverage['insurance_plan'] or '')!=(case_source['policy']['insurance_plan'] or ''):frappe.throw('原生保障单与患者保单的保障计划不一致。')
    eligibility=None;code=None;system=None;price_list=None
    if coverage['item_eligibility']:
        eligibility=read_native('Item Insurance Eligibility',coverage['item_eligibility'],user)
        if eligibility['item_code']!=item['name'] or (eligibility['insurance_plan'] or '')!=(case_source['policy']['insurance_plan'] or ''):frappe.throw('项目适格性记录的收费项目或保障计划不一致。')
        if eligibility['eligibility_for']=='Service':
            if (eligibility['template_dt'],eligibility['template_dn'])!=('Therapy Type',therapy['name']):frappe.throw('项目适格性记录属于其他原生服务。')
        elif eligibility['eligibility_for']!='Item' or eligibility['template_dt'] or eligibility['template_dn']:frappe.throw('原生项目适格性对象不明确。')
        if eligibility['code_value']:
            code=native('Code Value',eligibility['code_value'],user);system=native('Code System',code['code_system'],user)
            if eligibility['code_system'] and eligibility['code_system']!=system['name']:frappe.throw('项目适格性标准编码的所属系统不一致。')
            if coverage['code_system'] and coverage['code_system']!=system['name'] or coverage['code_value'] and coverage['code_value']!=code['name']:frappe.throw('原生保障单与项目适格性的标准编码矛盾。')
    if coverage['price_list']:
        price_list=read_native('Price List',coverage['price_list'],user)
        if price_list['currency']!=value['currency']:frappe.throw('实际价目表币种与本次核对币种不一致，不进行默认汇率换算。')
    counter_input={k:coverage[k] for k in ('status','qty','qty_invoiced','coverage_amount','coverage_amount_invoiced','coverage','discount','price_list_rate','amount','patient_payable')}
    try:remaining=balance(counter_input);error=None
    except ValueError as e:remaining=None;error=str(e)
    if coverage['docstatus']!='1':remaining=None;error='原生保障单未提交或已作废，不能作为可用额度。'
    if active:
        if day(service_on or value['valid_from'])<day(value['valid_from']) or day(service_on or value['valid_from'])>day(value['valid_to']):frappe.throw('实际服务日不在本项目保障关联的期间内。')
        if therapy['disabled']=='1' or therapy['is_billable']!='1' or item['disabled']=='1' or item['is_sales_item']!='1':frappe.throw('原生治疗项目或收费项目已停用或不支持计费。')
        if coverage['docstatus']!='1' or coverage['mode_of_approval'] not in ('Manual','Automatic'):frappe.throw('须使用已提交并明确批准方式的原生保障单。')
        if error:frappe.throw(error)
        if not eligibility or eligibility['is_active']!='1' or not eligibility['valid_from'] or day(value['valid_from'])<day(eligibility['valid_from']) or eligibility['valid_till'] and day(value['valid_to'])>day(eligibility['valid_till']):frappe.throw('须核对启用且覆盖本次关联期间的项目适格性记录。')
        if not coverage['coverage_validity_end_date'] or day(value['valid_to'])>day(coverage['coverage_validity_end_date']):frappe.throw('项目保障关联超过原生保障有效期或有效期不明。')
        if not code or not system or system['disabled']=='1':frappe.throw('原生项目适格性尚无可核对的标准编码。')
        if not price_list or price_list['enabled']!='1' or price_list['selling']!='1':frappe.throw('保障单尚无可核对的有效销售价目表及币种。')
        if uom['must_be_whole_number']=='1' and any(decimal(coverage[k])!=decimal(coverage[k]).to_integral_value() for k in ('qty','qty_invoiced')):frappe.throw('原生保障数量与项目整数计量要求不一致。')
        catalog=json.loads(policy.content_json)['catalog'];mapped=[r for r in catalog if (r['therapy_type'],r['item_code'])==(therapy['name'],item['name'])]
        if len(mapped)!=1 or (mapped[0]['code_system'],mapped[0]['code_value'])!=(system['name'],code['name']):frappe.throw('实际服务日医保目录与原生项目保障的标准编码不一致。')
    stable=dict(schema='rehab-insurance-coverage-source-v1',case=identity,therapy=therapy,item=item,uom=uom,currency=value['currency'],coverage={k:v for k,v in coverage.items() if k not in MUTABLE},eligibility=eligibility,code=code,code_system=system,price_list=price_list)
    live=dict(coverage_name=coverage['name'],status=coverage['status'],docstatus=coverage['docstatus'],remaining=remaining,balance_error=error,currency=price_list['currency'] if price_list else None,billing_uom=uom['name'],counters={k:coverage[k] for k in sorted(MUTABLE)},pool_key=coverage['name'])
    return stable,live,policy
