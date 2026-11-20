"""Bound signature adapter contract. Unconfigured clinical sources stay blocked."""
import frappe

UNCONFIGURED='CA 验签服务尚未接入，系统不会放行任何康复治疗或计费。'


def signature_provider(company=None):
    from rehab.demo_adapter_scope import configuration
    if configuration(company):
        from rehab.demo_signature_provider import DemoSignatureProvider
        return DemoSignatureProvider()
    names=frappe.get_hooks('rehab_signature_provider') or []
    if len(names)>1:frappe.throw('签署适配器不唯一，请先核对机构接口配置。')
    if not names:return None
    adapter=frappe.get_attr(names[0])()
    if not adapter or adapter.scope!='Clinical' or not adapter.name or any(not callable(getattr(adapter,method,None)) for method in ('request_order','verify_order','capture','document')):frappe.throw('正式签署适配器缺少完整验证契约。')
    return adapter


def integration_status():
    # A local demonstration registry never reports that hospital services exist.
    return {'his':{'status':'not_configured'},'ca':{'status':'configured' if signature_provider() else 'not_configured'}}


def signature_provider_error(order=None):
    adapter=signature_provider(order.get('company') if order is not None else None)
    if not adapter:return UNCONFIGURED
    if order is None:return None
    try:
        value=adapter.verify_order(order)
        expected=dict(order_name=order.name,order_digest=order.order_digest,company=order.company,patient=order.patient,actor=order.signed_by,scope=adapter.scope)
        if not isinstance(value,dict) or value.get('verified') is not True or any(value.get(k)!=v for k,v in expected.items()):return '原医嘱、签署身份、范围或验证依据不一致。'
    except (frappe.ValidationError,frappe.PermissionError,frappe.DoesNotExistError,ValueError):return '原医嘱签署证明不可验证，请核对原始版本及签署接口。'
    return None


def require_signature_provider(order=None):
    error=signature_provider_error(order)
    if error:frappe.throw(error)
    if order is None:frappe.throw('须根据本次原医嘱核验签署，不能仅凭接口状态放行。')


def request_ca_signature(order):
    adapter=signature_provider(order.company)
    if not adapter:frappe.throw('CA 电子签章尚未接入。临床确认已保留，医嘱将停留在待签章状态，治疗和计费继续锁定。请在确定 CA 厂商及验签接口后配置正式适配器。')
    return adapter.request_order(order)


def verify_capture(case,signature):
    adapter=signature_provider(case.company)
    return adapter.capture(case,signature) if adapter else None


def document_verification(case,snapshot,fresh):
    adapter=signature_provider(case.company)
    if not adapter:return dict(verified=False,scope='Unconfigured',provider_status='NotConfigured',label='CA 服务尚未接入，采集记录未验证。',proofs=[])
    value=adapter.document(case,snapshot,fresh)
    if not isinstance(value,dict) or value.get('scope')!=adapter.scope:frappe.throw('文书验证接口返回范围无效。')
    if value.get('verified') is True and (not fresh or value.get('snapshot_digest')!=case.snapshot_digest or value.get('source_digest')!=case.source_digest):frappe.throw('文书验证接口没有绑定当前原文及来源。')
    return dict(value,provider_status='Demonstration' if adapter.scope=='Demonstration' else 'Configured')


def assert_execution_document(task,run, *, billing=False):
    """Same original execution, fresh delegation and every required party."""
    from rehab.consent_rules import CASE
    rows=frappe.get_all(CASE,filters={'source_doctype':run.doctype,'source_name':run.name,'status':['in',['Open','Collected']]},pluck='name',limit_page_length=2)
    if len(rows)!=1 or frappe.db.exists(CASE,{'source_doctype':'Rehab Treatment Task','source_name':task.name,'status':['in',['Open','Collected']]}):frappe.throw('本次执行须有唯一、当前有效的原执行文书。')
    if billing:
        from rehab.consent_sources import current

        frappe.db.sql(f'select name from `tab{CASE}` where name=%s for update nowait', (rows[0],))
        case=frappe.get_doc(CASE, rows[0], for_update=True)
        _,snapshot,fresh=current(case, True)
    else:
        from rehab.consent_api import staff_case

        case,snapshot,fresh,_=staff_case(rows[0],True)
    if (case.company,case.patient,case.source_name)!=(task.company,task.patient,run.name):frappe.throw('签署文书与本次原执行身份不一致。')
    value=document_verification(case,snapshot,fresh)
    if value.get('verified') is not True:frappe.throw(value.get('label') or '本次执行的必需签署尚未验证。')
    return None if billing else value

