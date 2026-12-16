"""Professional financial authority, independent of technical administration."""
import frappe
from rehab.assessment_api import _visible_link
from rehab.protocol_permissions import fields_allowed
from rehab.referral_api import enabled
from rehab.billing_v11_readcache import cached

ROLES={
 'billing':{'Rehab Billing Clerk'}, 'reconcile':{'Rehab Reconciliation Supervisor'},
 'refund_review':{'Rehab Refund Reviewer'}, 'compensation':{'Rehab Billing Compensation Reviewer'},
 'catalog':{'Rehab Price Administrator'}, 'catalog_review':{'Rehab Price Reviewer'},
 'catalog_clinical':{'Rehab Price Clinical Reviewer'},
 'insurance':{'Rehab Insurance Officer'}, 'insurance_review':{'Rehab Insurance Reviewer'},
 'report':{'Rehab Reconciliation Supervisor','Rehab Auditor'},
}
ALL=set().union(*ROLES.values())
MENU_CAPS={'01':('billing','reconcile','refund_review','compensation','report'),'02':('billing','reconcile','refund_review','compensation','report'),
    '03':('billing','reconcile','compensation','catalog','catalog_review','catalog_clinical','insurance','insurance_review','report'),'04':('insurance','insurance_review','report')}
def menus(company='',department=''):
    return [menu for menu,caps in MENU_CAPS.items() if frappe.session.user=='Administrator' or any(can(cap,company,department) for cap in caps)]
def roles(user=None):
    from rehab.patient_v7_api import live_roles
    user=user or frappe.session.user
    return cached('roles',user,lambda:live_roles(user))
def can(capability='read',company='',department='',user=None):
    user=user or frappe.session.user
    return cached('can',(capability,company,department,user),lambda:_can(capability,company,department,user))
def _can(capability,company,department,user):
    if not enabled(user):return False
    if company and capability=='report':
        from rehab.role_scope import report_allowed
        if not report_allowed(company,department,user=user):return False
    actual=roles(user)
    if capability=='read':allowed=bool(actual&ALL) or user=='Administrator'
    else:allowed=bool(actual&ROLES.get(capability,set()))
    return bool(allowed and (not company or _visible_link('Company',company,user) and scoped_value('Company',company,user)) and
        (not department or _visible_link('Medical Department',department,user) and scoped_value('Medical Department',department,user)))
def scoped_value(allow,value,user=None,doctype='Rehab Billing Workspace'):
    user=user or frappe.session.user
    def read():
        rows=frappe.get_all('User Permission',filters={'user':user,'allow':allow},fields=['for_value','applicable_for'],limit_page_length=10001)
        if len(rows)>10000:return False
        values={r.for_value for r in rows if not r.applicable_for or r.applicable_for==doctype}
        return not values or value in values
    return cached('user_scope',(allow,value,user,doctype),read)
def require(capability='read',company='',department='',user=None):
    if not can(capability,company,department,user):frappe.throw('需要本次费用业务的专业岗位及机构、科室权限。',frappe.PermissionError)
def require_global_scope(capability,company,user=None):
    user=user or frappe.session.user;require(capability,company,user=user)
    if frappe.db.exists('User Permission',{'user':user,'allow':'Medical Department'}):frappe.throw('当前人员有科室范围限制，不能办理或审核适用于全机构的业务。',frappe.PermissionError)
def reviewer(user,capability,company,department='',author=''):
    if not user or user in (author,frappe.session.user):frappe.throw('请指定另一位具有相应专业审批权限的审核人。')
    require(capability,company,department,user);return user
def native(doctype,name,fields=(),lock=False):
    return cached('native',(doctype,name,tuple(sorted(fields))),lambda:_native(doctype,name,fields,lock),lock=lock or doctype=='File')
def _native(doctype,name,fields,lock):
    require()
    if not fields_allowed(doctype,set(fields)|{'name'}) or not _visible_link(doctype,name):frappe.throw('没有原业务及所需字段的读取权限。',frappe.PermissionError)
    doc=frappe.get_doc(doctype,name,for_update=lock);doc.check_permission('read');return doc

def read_kind(kind,company,department=''):
    require('read',company,department)
    from rehab.role_scope import require_report
    require_report(company,department)
    if frappe.session.user=='Administrator':return
    if kind=='Evidence':caps=tuple(ROLES)  # Parent/source authorization still applies in S.read.
    elif kind.startswith(('Catalog','Mapping','Price')):caps=('billing','reconcile','compensation','catalog','catalog_review','catalog_clinical','insurance','insurance_review','report')
    elif kind.startswith(('Insurance','Exception')):caps=('insurance','insurance_review','report')
    else:caps=('billing','reconcile','refund_review','compensation','report')
    if not any(can(c,company,department) for c in caps):frappe.throw('当前专业岗位不具有此类财务资料的读取职责。',frappe.PermissionError)
