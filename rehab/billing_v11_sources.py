"""Actual execution facts and original billing guards; no clinical state mutations."""
import frappe
from contextlib import contextmanager
from contextvars import ContextVar
from rehab import billing_v11_policy as P
from rehab.assessment_rules import digest
from rehab.patient_v7_api import serial
from rehab.referral_api import visit
from rehab.protocol_permissions import fields_allowed
from rehab.billing_v11_readcache import cached

_insurance_scope=ContextVar('rehab_v11_insurance_read_scope',default=None)
CLINICAL={'Rehab Order','Rehab Treatment Task','Rehab Clinical Record','Rehab Nursing Task'}

@contextmanager
def insurance_sources(company):
    """Private V11 read projection; never grants native writes or generic access."""
    if frappe.session.user!='Administrator' and not any(P.can(c,company) for c in ('insurance','insurance_review','report')):P.require('insurance',company)
    previous=_insurance_scope.get()
    if previous and previous!=(frappe.session.user,company):frappe.throw('医保来源读取范围不能在同次核对中更换。',frappe.PermissionError)
    token=_insurance_scope.set((frappe.session.user,company))
    try:yield
    finally:_insurance_scope.reset(token)

def clinical_context(doctype,user=None):
    scope=_insurance_scope.get()
    return bool(scope and scope[0]==(user or frappe.session.user)==frappe.session.user and doctype in CLINICAL)

def clinical_visible(doctype,name,user=None,seen=None):
    """None delegates to native access; False means current scoped source denied."""
    if not clinical_context(doctype,user):return None
    seen=set(seen or ())
    if (doctype,name) in seen:return False
    seen.add((doctype,name))
    try:
        from rehab.insurance_history_sources import FIELDS
        extra={'Rehab Order':{'patient_encounter','inpatient_record','clinical_department','care_setting'},
            'Rehab Treatment Task':{'rehab_order','department'},'Rehab Clinical Record':{'treatment_task','nursing_task'},
            'Rehab Nursing Task':{'treatment_task','rehab_order'}}[doctype]
        doc=projection(doctype,name,set(FIELDS[doctype])|extra)
        if doc.company!=_insurance_scope.get()[1] or not doc.patient:return False
        P.native('Patient',doc.patient,{'name'});P.require('read',doc.company)
        if doctype=='Rehab Order':
            from rehab.treatment_hold_rules import order_encounter
            P.require('read',doc.company,doc.get('clinical_department') or '')
            key=order_encounter(doc)
            if not key:return False
            encounter=visit(doc.patient,key,expected_company=doc.company)
            P.require('read',doc.company,encounter.get('medical_department') or '')
        else:
            targets=[]
            if doc.get('rehab_order'):targets.append(('Rehab Order',doc.rehab_order))
            if doc.get('treatment_task'):targets.append(('Rehab Treatment Task',doc.treatment_task))
            if doc.get('nursing_task'):targets.append(('Rehab Nursing Task',doc.nursing_task))
            if not targets or any(not clinical_visible(dt,n,user,seen) for dt,n in targets):return False
            for dt,n in targets:
                parent=frappe.get_doc(dt,n)
                if (parent.patient,parent.company)!=(doc.patient,doc.company):return False
            P.require('read',doc.company,doc.get('department') or '')
        return True
    except (frappe.PermissionError,frappe.DoesNotExistError):return False

def clinical_list(doctype,reader,**kwargs):
    """Only fixed name-membership reads; full native field checks remain upstream."""
    if not clinical_context(doctype,kwargs.get('user')):return None
    if kwargs.get('fields')!=['name'] or kwargs.get('pluck') or kwargs.get('or_filters') or kwargs.get('group_by'):
        frappe.throw('专业医保投影仅支持完整原始记录身份核对。',frappe.PermissionError)
    kwargs.pop('user',None)
    rows=reader(doctype,**kwargs)
    return [row for row in rows if clinical_visible(doctype,row.name)]

def projection(doctype,name,fields,lock=False):
    return cached('projection',(doctype,name,tuple(sorted(fields))),lambda:_projection(doctype,name,fields,lock),lock=lock)
def _projection(doctype,name,fields,lock=False):
    """Financial endpoint only; does not grant generic clinical document access."""
    if not any(P.can(cap) for cap in ('billing','reconcile','refund_review','compensation','insurance','insurance_review','report')) and frappe.session.user!='Administrator':P.require('billing')
    if not fields_allowed(doctype,set(fields)|{'name','modified'}):frappe.throw('收费岗位尚未获授权读取所需原始字段。',frappe.PermissionError)
    # Honour explicit source-record restrictions in addition to patient/company
    # and department restrictions below. The clinical role hooks stay unchanged.
    restrictions=frappe.get_all('User Permission',filters={'user':frappe.session.user,'allow':doctype},fields=['for_value','applicable_for'],limit_page_length=10001)
    if len(restrictions)>10000:frappe.throw('原始记录授权范围过大，须完整核对。')
    values={r.for_value for r in restrictions if not r.applicable_for or r.applicable_for==doctype}
    if values and name not in values:frappe.throw('原始业务记录不在本人的明确授权范围。',frappe.PermissionError)
    doc=frappe.get_doc(doctype,name,for_update=lock)
    for allow,field in (('Company','company'),('Patient','patient'),('Medical Department','department'),('Medical Department','clinical_department')):
        if doc.get(field) and not P.scoped_value(allow,doc.get(field),doctype=doctype):frappe.throw('原业务的患者、机构或科室超出明确来源授权。',frappe.PermissionError)
    return doc

def execution(name,lock=False):
    return cached('execution',name,lambda:_execution(name,lock),lock=lock)
def _execution(name,lock=False):
    task=projection('Rehab Treatment Task',name,{'patient','company','department','rehab_order','therapy_type','status','therapy_session','starts_at','ends_at'},lock)
    order=projection('Rehab Order',task.rehab_order,{'patient','company','therapy_type','status','order_digest','inpatient_record','patient_encounter','care_setting'},lock)
    from rehab.treatment_hold_rules import order_encounter
    key=order_encounter(order)
    if not key:frappe.throw('原医嘱缺少本次就诊关联。')
    encounter=visit(task.patient,key)
    department=task.get('department') or encounter.get('medical_department') or ''
    P.require('read',task.company,department)
    P.require('read',task.company,encounter.get('medical_department') or '')
    if (order.patient,order.company,order.therapy_type)!=(task.patient,task.company,task.therapy_type):frappe.throw('原医嘱与执行身份不一致。')
    names=frappe.get_all('Rehab Treatment Execution',filters={'treatment_task':task.name},pluck='name',limit_page_length=2)
    if len(names)!=1:frappe.throw('本次治疗缺少唯一实际执行记录。')
    run=projection('Rehab Treatment Execution',names[0],{'treatment_task','patient','company','rehab_order','encounter_key','status','actual_start','actual_end','amount','unit','actor','end_request_digest','episode'},lock)
    if (run.patient,run.company,run.rehab_order,run.encounter_key)!=(task.patient,task.company,order.name,key):frappe.throw('实际执行与医嘱患者、机构或就诊关联不一致。')
    result=serial(dict(task=task.name,execution=run.name,patient=task.patient,company=task.company,department=department,encounter_key=key,
        patient_episode=run.get('episode') or '',therapy_type=task.therapy_type,order=order.name,order_status=order.status,order_digest=order.order_digest,
        execution_status=run.status,task_status=task.status,actual_start=run.actual_start,actual_end=run.actual_end,quantity=run.amount,unit=run.unit,
        actor=run.actor,session=task.therapy_session,task_modified=task.modified,execution_modified=run.modified,end_digest=run.end_request_digest))
    result['patient_name']=P.native('Patient',task.patient,{'patient_name'}).patient_name
    result['actor_name']=frappe.db.get_value('User',source_actor,'full_name') if (source_actor:=result.get('actor')) else ''
    from rehab.integrations import signature_provider_error
    from rehab.state import CONTENT_FIELDS,PROTECTED_FIELDS
    signature_fields=set(CONTENT_FIELDS)|set(PROTECTED_FIELDS)
    full_order=projection('Rehab Order',order.name,signature_fields) if fields_allowed('Rehab Order',signature_fields) else None
    provider_error=signature_provider_error(full_order) if full_order else '当前岗位缺少原医嘱签署内容及证据字段权限。'
    result['signature_status']='Not Configured' if provider_error else 'Unverified'
    result['signature_message']=provider_error or '尚未核对完整签章证据。'
    result['order_signature_status']='Not Configured' if provider_error else 'Unverified'
    result['order_signature_message']=result['signature_message']
    if not provider_error:
        from rehab.state import authorization_error
        if full_order:
            from rehab.demo_adapter_scope import PROVIDER
            error=authorization_error(full_order);result['order_signature_status']='Unverified' if error else 'Demo Verified' if full_order.signature_provider==PROVIDER else 'Verified';result['order_signature_message']=error or ('【演示】原医嘱已通过本地软件验证，不是医院 CA 签章。' if full_order.signature_provider==PROVIDER else '原医嘱签署内容及证据已核验。')
            result['signature_message']='尚须核对执行文书与患者、治疗师签署；医嘱签章不代表全部收费签署完成。'
    result['source_digest']=digest(result)
    return result

def billable(source):
    from rehab.guards import _authorized_order
    _authorized_order(source['order'],patient=source['patient'],therapy_type=source['therapy_type'],company=source['company'])
    if source['execution_status']!='Ended' or source['task_status']!='Completed' or not source['session']:frappe.throw('须核对完整实际执行与已提交原生治疗；中断执行须另行专业核对，不能自动收费。')
    session=projection('Therapy Session',source['session'],{'docstatus','patient','company','rehab_order','rehab_treatment_task'})
    if session.docstatus!=1 or (session.patient,session.company,session.rehab_order,session.rehab_treatment_task)!=(source['patient'],source['company'],source['order'],source['task']):frappe.throw('原生治疗提交状态或关联已变化。')
    from rehab.execution_document_gate import invoice_gate
    invoice=frappe.get_doc(dict(doctype='Sales Invoice',docstatus=1,patient=source['patient'],company=source['company'],items=[dict(rehab_order=source['order'],reference_dt='Therapy Session',reference_dn=source['session'])]))
    invoice_gate(invoice)
    return True

def candidates(filters):
    criteria={'status':['in',['Ended','Interrupted']]}
    for key in ('patient','company'):
        if filters.get(key):criteria[key]=filters[key]
    if filters.get('date'):criteria['actual_start']=['between',[filters['date']+' 00:00:00',filters['date']+' 23:59:59.999999']]
    # Every ID is passed through execution() before being returned to a caller.
    # Native task-query clinical roles intentionally remain unchanged.
    rows=frappe.get_all('Rehab Treatment Execution',filters=criteria,pluck='treatment_task',limit_page_length=1001,order_by='actual_start desc,name')
    if len(rows)>1000:frappe.throw('请缩小业务日期、机构或患者范围。')
    return rows
