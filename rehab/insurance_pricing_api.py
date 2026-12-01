"""Read sealed prices and create a real, reviewable invoice for a completed task."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.model import get_permitted_fields
from frappe.utils import today
from rehab.screening_api import atomic
from rehab.protocol_api import actor_lock,checked,version
from rehab.protocol_permissions import fields_allowed
from rehab.patient_portal_rules import consent,digest
from rehab.permissions import is_manager
from rehab.insurance_sources import require_staff,deny
from rehab.insurance_reservation_api import task_read,project
from rehab.insurance_reservation import by_task,raw_pool,assert_task
from rehab.insurance_pricing import ROW,verify_hold_pricing,validate_reserved_prices
from rehab.assessment_api import _visible_link
from rehab.state import authorization_error


def access_prices(task):
    require_staff();t=task_read(task);r=by_task(t.name)
    if not r:frappe.throw('本任务尚无医保额度预留。')
    project(r)
    allowed=set(get_permitted_fields('Sales Invoice Item',parenttype='Sales Invoice',user=frappe.session.user,permission_type='read'))
    if not set(ROW).issubset(allowed) or not fields_allowed('Sales Invoice',{'name','patient','company','customer','currency','selling_price_list','items'}):deny('没有当前计价明细及实际收费来源的完整读取权限。')
    return t,r


def existing_invoice(task,lock=False):
    if not task.therapy_session:return None
    suffix='for update nowait' if lock else 'lock in share mode'
    found=frappe.db.sql("select distinct p.name,p.docstatus from `tabSales Invoice Item` i join `tabSales Invoice` p on p.name=i.parent where i.reference_dt='Therapy Session' and i.reference_dn=%s and p.docstatus!=2 and i.docstatus!=2 and coalesce(p.is_return,0)=0 limit 2 "+suffix,(task.therapy_session,))
    if not found:return None
    if len(found)!=1 or not _visible_link('Sales Invoice',found[0][0]):deny('该实际治疗已有收费记录，须由具备原记录权限的岗位核对。')
    return dict(invoice=found[0][0],docstatus=found[0][1])


@business_whitelist(methods=['POST'])
def get_pricing(task):
    t,r=access_prices(task);p=json.loads(r.content_json).get('pricing');current=False
    if p:
        try:verify_hold_pricing(r,raw_pool(r.coverage));current=True
        except frappe.ValidationError:pass
    found=existing_invoice(t);blocked=authorization_error(frappe.get_doc('Rehab Order',t.rehab_order))
    return dict(task=t.name,status=r.status,reservation_modified=str(r.modified),pricing_current=current,pricing=dict(row=p['row'],currency=p['currency'],billing_uom=p['billing_uom'],price_list=p['price_list'],money_precision=p['environment']['precisions']['insurance_coverage_amount'],rounding_method=p['environment']['settings']['effective_rounding_method']) if p else None,existing_invoice=found,creation_blocked_reason=blocked or '',can_create_invoice=bool(not found and not blocked and is_manager() and t.status=='Completed' and r.status=='Held' and current and frappe.has_permission('Sales Invoice','create')),medical_policy_authorized=False,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def create_invoice(task,expected_modified,confirmed=False):
    actor_lock();checked(consent,confirmed);d,existing=_prepare_invoice(task,expected_modified)
    if existing:return existing
    # Fixed, already reviewed insurance pricing is a native business option.
    # No permission, validation, signature, billing or GL bypass flags are set.
    d.insert();validate_reserved_prices(d)
    return dict(invoice=d.name,docstatus=d.docstatus,already_exists=False,submitted=False,medical_policy_authorized=False,clinical_execution_authorized=False)


def _prepare_invoice(task,expected_modified):
    t,r=access_prices(task)
    if not is_manager() or not frappe.has_permission('Sales Invoice','create'):deny('仅具备原生收费创建权限的康复管理岗位可按预留建立收费。')
    t=task_read(t.name,True);r=by_task(t.name);raw_pool(r.coverage);r=by_task(t.name,True);version(r,expected_modified)
    if t.status!='Completed' or not t.therapy_session:frappe.throw('实际治疗记录提交且任务完成后，才能创建收费草稿。')
    session=frappe.get_doc('Therapy Session',t.therapy_session,for_update=True);session.check_permission('read')
    if session.docstatus!=1 or session.get('rehab_treatment_task')!=t.name or any(session.get(k)!=t.get(k) for k in ('rehab_order','patient','company','therapy_type')):frappe.throw('原生实际治疗来源与当前任务不一致。')
    found=existing_invoice(t,True)
    if found:
        d=frappe.get_doc('Sales Invoice',found['invoice'],for_update=True);d.check_permission('read')
        return None,dict(invoice=d.name,docstatus=d.docstatus,already_exists=True,submitted=False)
    if r.status!='Held':frappe.throw('实际治疗任务缺少可结转的有效预留。')
    assert_task(t);source=raw_pool(r.coverage);p=verify_hold_pricing(r,source)
    if not fields_allowed('Patient',{'name','customer'}) or not _visible_link('Patient',t.patient) or not fields_allowed('Patient Insurance Policy',{'name','policy_number'}) or not _visible_link('Patient Insurance Policy',source['insurance_policy']):deny('缺少实际收费客户或原保单编号的来源权限。')
    customer=frappe.db.sql('select customer from tabPatient where name=%s lock in share mode',(t.patient,))[0][0]
    policy=frappe.db.sql('select policy_number from `tabPatient Insurance Policy` where name=%s lock in share mode',(source['insurance_policy'],))[0][0]
    if not customer:frappe.throw('患者缺少原生收费客户，不能猜测结算往来方。')
    row=dict(**p['row'],item_code=p['item_code'],uom=p['billing_uom'],stock_uom=p['billing_uom'],conversion_factor=1,reference_dt='Therapy Session',reference_dn=session.name,rehab_order=t.rehab_order,insurance_coverage=r.coverage,insurance_payor=source['insurance_payor'],patient_insurance_policy=policy)
    d=frappe.get_doc(dict(doctype='Sales Invoice',patient=t.patient,company=t.company,customer=customer,posting_date=today(),due_date=today(),currency=p['currency'],conversion_rate=1,selling_price_list=p['price_list'],price_list_currency=p['currency'],plc_conversion_rate=1,ignore_pricing_rule=1,items=[row]))
    return d,None
