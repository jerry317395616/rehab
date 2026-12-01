"""Permission-scoped multidimensional actual operations and accounting reports."""
from rehab.function_access import business_whitelist, business_functions
import frappe
from rehab.economics_rules import request,aggregate,DIMENSIONS,COST_DIMENSIONS,number,n,exact_arithmetic
from rehab.economics_sources import access,collect,Native,deny
from rehab.economics_api import certification
from rehab.insurance_current import current_sources,source_visible
from rehab.protocol_api import checked
from rehab.patient_portal_rules import digest,page


@business_whitelist(methods=['POST'])
def get_options():
    access();roles=set(business_functions());admin=frappe.session.user=='Administrator'
    finance=admin or bool(roles&{'Accounts User','Accounts Manager'})
    return dict(dimensions=list(DIMENSIONS),can_finance=finance,can_manage=admin or {'Rehab Manager','Accounts Manager'}<=roles,can_read_economics=finance and (admin or bool(roles&{'Rehab Manager','Rehab Auditor'})))


@business_whitelist(methods=['POST'])
@exact_arithmetic
def get_report(company,starts_on,ends_on,dimensions,filters=None,financial=False):
    if financial is not True and financial is not False:frappe.throw('请选择运营或原生财务分析。')
    access(financial);q=checked(request,company,starts_on,ends_on,dimensions,filters)
    types={'department':'Medical Department','therapy_type':'Therapy Type','equipment':'Rehab Resource','team':'Rehab Therapy Team','area':'Rehab Treatment Area'}
    with current_sources():
        for k,value in q['filters'].items():
            if k in types and not source_visible(types[k],value):deny()
        data,frozen=checked(collect,q,financial);certificate=certification(company,q['starts_on'],q['ends_on'],frozen) if financial else None
        result=checked(aggregate,data,q,financial,certificate);result.update(query=q,financial=financial,currency=data['currency'] if financial else None,source_digest=digest(frozen),source_count=len(data['sources']),certification=certificate,clinical_execution_authorized=False,billing_authorized=False)
        if financial:result['company_cost_control']=dict(native_GL_expense=n(sum((number(x['amount']) for x in data['costs']),start=number('0'))),outside_rehab=n(sum((number(x['amount']) for x in data['costs'] if x['outside_rehab']),start=number('0'))),unallocated=n(sum((number(x['amount']) for x in data['costs'] if not x['outside_rehab'] and not x['allocations']),start=number('0'))))
        return result


@business_whitelist(methods=['POST'])
def get_sources(company,starts_on,ends_on,dimensions,filters=None,financial=False,page_number=1,source_digest=None):
    if financial is not True and financial is not False:frappe.throw('来源用途无效。')
    access(financial);q=checked(request,company,starts_on,ends_on,dimensions,filters);p=checked(page,page_number)
    with current_sources():
        data,frozen=checked(collect,q,financial)
        if source_digest!=digest(frozen):frappe.throw('原生来源已变化，请重新查询报表后追溯，不能拼接不同快照。')
        start=(p-1)*20;return dict(rows=data['sources'][start:start+20],page=p,total=len(data['sources']),has_more=len(data['sources'])>start+20,source_digest=source_digest)
