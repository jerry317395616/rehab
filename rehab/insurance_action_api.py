"""Native proposal preflight and actor-bound clinical risk acknowledgement."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime
from rehab.knowledge_permissions import staff
from rehab.insurance_sources import deny
from rehab.insurance_current import current_sources,read_doc,source_visible
from rehab.insurance_action_sources import STAGES,collect_action,control
from rehab.insurance_action_rules import TYPES,clinical_result
from rehab.insurance_action_gate import persist
from rehab.protocol_api import actor_lock,checked,request_key
from rehab.patient_portal_rules import text,page,consent,canonical,digest
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation
from rehab.protocol_permissions import fields_allowed

SESSION_FIELDS={'patient','company','therapy_type','rehab_order','rehab_treatment_task','therapy_plan','appointment','service_request','practitioner','start_date','start_time','duration'}
CARE_FIELDS={'expected_modified','answers','outcome','adverse_event','adverse_notes','actual_start','actual_end','nursing_task'}
INVOICE_FIELDS={'patient','company','customer','posting_date','due_date','currency','conversion_rate','selling_price_list','price_list_currency','plc_conversion_rate','ignore_pricing_rule','disable_rounded_total','naming_series','items','taxes','taxes_and_charges','discount_amount','additional_discount_percentage','apply_discount_on','set_posting_time','posting_time','is_pos','update_stock','set_warehouse','cost_center','debit_to','territory','customer_address','shipping_address_name','contact_person','company_address','payment_terms_template','payment_schedule','terms','tc_name','remarks'}


def access():
    if not staff():deny('实时医保核验仅供当前有业务权限的医院人员操作。')


def parameters(value,allowed):
    if value is None:return {}
    if isinstance(value,str):
        if len(value.encode())>256*1024:frappe.throw('本次原生业务内容超过预核验范围。')
        try:value=json.loads(value)
        except ValueError:frappe.throw('本次原生业务内容无效。')
    if not isinstance(value,dict) or not set(value)<=set(allowed):frappe.throw('本次原生业务包含未支持字段；不能提交历史、金额合计或权限标志。')
    return value


def _visible_context(doc):
    if not source_visible('Patient',doc.patient) or not source_visible('Company',doc.company):deny()


def _invoice_values(d):
    from rehab.funding_sources import price_authority
    price_authority();d.check_permission('create' if d.is_new() or not d.name else 'write');_visible_context(d)
    for row in d.items:
        if row.get('reference_dt')=='Therapy Session' and row.get('reference_dn'):
            source=read_doc('Therapy Session',row.reference_dn);source.check_permission('read')
    # Native accounting calculations, no save/run_method hooks or GL posting.
    # The actual insert/save still repeats the complete native validation chain.
    d.set_missing_values();d.calculate_taxes_and_totals()
    from rehab.guards import validate_sales_invoice
    from rehab.funding_guard import invoice_gate
    from rehab.insurance_pricing import canonical_money,validate_reserved_prices
    validate_sales_invoice(d);invoice_gate(d);canonical_money(d);validate_reserved_prices(d)
    return d


def proposal(dt,name,action,values=None):
    access()
    if not isinstance(dt,str) or dt not in STAGES:frappe.throw('不支持此原生医保核验业务。')
    if dt=='Rehab Clinical Record':
        if action not in ('save','submit'):frappe.throw('请选择专项或护理记录的实际保存或归档。')
        from rehab.care_api import _prepare_record_update
        p=parameters(values,CARE_FIELDS)
        if 'nursing_task' in p:
            from rehab.nursing_workbench_api import prepare_record
            prepare_record(checked(text,p.pop('nursing_task'),'本次护理任务'),name)
        return _prepare_record_update(name,p.get('expected_modified'),p.get('answers',{}),p.get('outcome',''),p.get('adverse_event'),p.get('adverse_notes',''),p.get('actual_start'),p.get('actual_end'),submit=action=='submit')[0]
    if dt=='Rehab Order':
        from rehab import workflow
        p=parameters(values,{'comment'})
        if action=='submit':return workflow._prepare_submit(name)
        if action=='review':return workflow._prepare_review(name,'accept',p.get('comment',''))[0]
        frappe.throw('请选择医嘱提交或临床确认操作。')
    if dt=='Rehab Treatment Task':
        from rehab import scheduling_api as api
        if action in ('accept','complete'):
            p=parameters(values,{'expected_modified','reason','therapy_session'});return api._prepare_change(name,action,**p)[0]
        if action=='schedule':
            p=parameters(values,{'rehab_order','assigned_to','starts_at','ends_at','room','equipment','notes','risk_acknowledged','request_id','therapy_team','native_appointment'})
            api._access()
            if not api._planner():deny()
            order=api._order(p.get('rehab_order'),lock=True,planning=True);payload=api._planning_payload(order.name,p.get('assigned_to'),p.get('starts_at'),p.get('ends_at'),p.get('room'),p.get('equipment'),p.get('notes',''),p.get('risk_acknowledged',0),p.get('native_appointment'))
            request_key('native-schedule-proposal',p.get('request_id'));api._slot(order,p.get('assigned_to'),payload['starts_at'],payload['ends_at'],p.get('room'),p.get('equipment'),therapy_team=p.get('therapy_team'),native_appointment=p.get('native_appointment'))
            if p.get('therapy_team'):payload['therapy_team']=p['therapy_team']
            if p.get('native_appointment'):payload['native_appointment_unit']=frappe.get_doc('Rehab Resource',p['room'],for_update=True).native_service_unit
            return frappe.get_doc(dict(doctype=dt,**payload,patient=order.patient,company=order.company,department=order.clinical_department,therapy_type=order.therapy_type,status='Scheduled',request_key=digest(dict(actor=frappe.session.user,request_id=p['request_id']))))
        if action in ('reschedule','transfer'):
            p=parameters(values,{'expected_modified','starts_at','ends_at','room','equipment','assigned_to','therapy_team','risk_acknowledged','reason'});api._access();original=api._read(name)
            if action=='transfer':
                p=parameters(values,{'expected_modified','assigned_to','therapy_team','reason'})
                return api._prepare_transfer(name,**p)[0][0][0]
            if not (api._planner() or action=='transfer' and original.assigned_to==frappe.session.user):deny()
            d,order=api._locked_task(name,p.get('expected_modified'))
            if d.get('native_appointment'):frappe.throw('该任务关联原生预约，请先取消任务并协调原预约，不能单独改期。')
            from rehab.prescription_policy import assert_unrecorded
            from rehab.care_api import assert_task_change_allowed
            assert_unrecorded(d);assert_task_change_allowed(d,action);api._rule(api.transition,d.status,action,manager=True)
            start=p.get('starts_at',d.starts_at);end=p.get('ends_at',d.ends_at);room=p.get('room',d.room);equipment=p.get('equipment',d.equipment);assigned=p.get('assigned_to',d.assigned_to);team=p.get('therapy_team',d.therapy_team)
            if action=='reschedule':api._planning_payload(order.name,d.assigned_to,start,end,room,equipment,'',p.get('risk_acknowledged',0))
            api._slot(order,assigned,start,end,room,equipment,exclude=d.name,therapy_team=team);d.update(dict(starts_at=start,ends_at=end,room=room,equipment=equipment,assigned_to=assigned,therapy_team=team,status='Scheduled'));return d
        frappe.throw('请选择实际排程、接单、改期、转派或完成操作。')
    if dt=='Therapy Session':
        p=parameters(values,SESSION_FIELDS)
        if name:d=frappe.get_doc(dt,name);d.check_permission('write')
        else:d=frappe.get_doc(dict(doctype=dt));d.check_permission('create')
        if action not in ('save','submit'):frappe.throw('请选择实际治疗保存或提交。')
        if not fields_allowed(dt,SESSION_FIELDS):deny()
        d.update(p);d.docstatus=1 if action=='submit' else 0;_visible_context(d)
        from rehab.guards import validate_therapy_session
        from rehab.scheduling_api import validate_native_reservations
        from rehab.care_api import validate_native_clinical_form
        from rehab.insurance_reservation import session_gate
        validate_therapy_session(d);validate_native_reservations(d);validate_native_clinical_form(d,'before_submit' if action=='submit' else 'validate');session_gate(d)
        return d
    if action=='create':
        p=parameters(values,{'expected_modified'})
        from rehab.insurance_pricing_api import _prepare_invoice
        d,existing=_prepare_invoice(name,p.get('expected_modified'))
        if existing:frappe.throw('该实际任务已有收费草稿，请对原发票执行保存或提交预核验。')
        return _invoice_values(d)
    p=parameters(values,{'posting_date','due_date','document'})
    if action not in ('save','submit','new'):frappe.throw('请选择原生收费保存或提交。')
    if action=='new':d=frappe.get_doc(dict(doctype=dt));d.check_permission('create')
    else:d=frappe.get_doc(dt,name);d.check_permission('read')
    if d.docstatus!=0 or d.get('is_return'):frappe.throw('本入口只核验尚未提交的实际正向收费；退费沿原单处理。')
    document=parameters(p.pop('document',None),INVOICE_FIELDS)
    for key,val in document.items():
        df=d.meta.get_field(key)
        if not df:frappe.throw('原生收费字段结构已变化。')
        if df.fieldtype=='Table':
            if not isinstance(val,list) or len(val)>1000:frappe.throw('原生收费子表超出完整在线范围。')
            allowed={'name','idx',*(x.fieldname for x in frappe.get_meta(df.options).fields)}
            from frappe.model import get_permitted_fields
            visible=set(get_permitted_fields(df.options,parenttype=dt,user=frappe.session.user,permission_type='read'))
            for row in val:
                if not isinstance(row,dict) or not set(row)<=allowed:frappe.throw('原生收费子表包含未支持字段。')
                if not set(row)<=visible:deny('缺少当前原生收费子表字段权限。')
                if row.get('name'):
                    old=frappe.db.sql('select parent,parenttype,parentfield from `tab'+df.options+'` where name=%s lock in share mode',(row['name'],))
                    if old and old[0]!=(d.name,dt,key):frappe.throw('原生收费明细不能从其他原单移入本次操作。')
        elif not fields_allowed(dt,{key}):deny()
    d.update(document);d.update(p);d.docstatus=1 if action=='submit' else 0
    return _invoice_values(d)


def replay(value):
    i=value['intent'].get('completion_target') or value['intent'];data=dict(i['data']);data['doctype']=i['doctype'];data['name']=i['native_name'] or i['name'];data['__islocal']=not bool(i['original_version'])
    return frappe.get_doc(data)


def authority(value):
    if value['intent'].get('batch'):
        for intent in value['intent']['batch']:authority(dict(intent=intent))
        first={**value,'intent':value['intent']['batch'][0]};return authority(first)
    access();d=replay(value);_visible_context(d)
    if d.doctype=='Rehab Clinical Record':
        from rehab.care_api import read_record
        read_record(d.name)
        from rehab.insurance_action_sources import CLINICAL
        if not fields_allowed(d.doctype,set(CLINICAL)):deny()
    elif d.doctype=='Rehab Order':
        original=read_doc(d.doctype,d.name);original.check_permission('read')
        if not fields_allowed('Rehab Order',set(value['intent']['data'])-{'docstatus'}):deny()
    elif d.doctype=='Rehab Treatment Task':
        from rehab import scheduling_api as api
        if d.is_new():api._order(d.rehab_order,planning=True)
        else:api._read(d.name)
    elif d.doctype=='Therapy Session':
        if d.is_new():
            from rehab.scheduling_api import _read
            _read(d.rehab_treatment_task)
        else:read_doc(d.doctype,d.name).check_permission('read')
        if not fields_allowed(d.doctype,SESSION_FIELDS):deny()
    else:
        from rehab.funding_sources import price_authority
        price_authority()
        if d.is_new():d.check_permission('create')
        else:read_doc(d.doctype,d.name).check_permission('read')
    return d


def read(name,recompute=True):
    access();d=frappe.get_doc(TYPES['check'],checked(text,name,'本次实时医保核验回执'));v=json.loads(d.payload_json)
    if canonical(v)!=d.payload_json or digest(v)!=d.payload_digest:frappe.throw('实时医保核验原始回执摘要不一致。')
    if d.actor!=frappe.session.user:deny('本次风险预核验及确认只供实际操作人员访问。')
    binding=(v['intent'].get('batch') or [v['intent']])[0]
    if binding.get('transfer_request'):
        from rehab.transfer_api import read_insurance_receipt
        return read_insurance_receipt(d,v,recompute)
    target=authority(v);current=False
    if not recompute:return d,v,None
    try:
        if v['intent'].get('batch'):
            from rehab.insurance_action_sources import collect_batch
            targets=[replay(dict(intent=i)) for i in v['intent']['batch']];results=collect_batch(targets);current=any(r['fingerprint']==d.fingerprint for r in results.values())
        else:
            result=collect_action(target);current=bool(result and result['fingerprint']==d.fingerprint)
    except frappe.PermissionError:raise
    except frappe.ValidationError:pass
    return d,v,current


@business_whitelist(methods=['POST'])
def get_status(doctype,name=None,action=None,values=None):
    access()
    if not isinstance(doctype,str) or doctype not in STAGES:frappe.throw('不支持此业务来源。')
    p=parameters(values,set(SESSION_FIELDS)|INVOICE_FIELDS|CARE_FIELDS|{'document','rehab_order','request_id','assigned_to','starts_at','ends_at','room','equipment','notes','risk_acknowledged','therapy_team','expected_modified','reason','therapy_session','comment','native_appointment'})
    if doctype=='Rehab Treatment Task' and action=='schedule':
        from rehab.scheduling_api import _order
        source=_order(p.get('rehab_order'),planning=True)
    elif doctype=='Sales Invoice' and action=='create':
        from rehab.insurance_pricing_api import access_prices
        source,_=access_prices(name)
    elif doctype=='Therapy Session' and not name:
        if p.get('rehab_treatment_task'):
            from rehab.scheduling_api import _read
            source=_read(p['rehab_treatment_task'])
        else:source=read_doc('Rehab Order',p.get('rehab_order'));source.check_permission('read')
    elif doctype=='Sales Invoice' and action=='new':
        document=parameters(p.get('document'),INVOICE_FIELDS);source=frappe.get_doc(dict(doctype=doctype,patient=document.get('patient'),company=document.get('company')));source.check_permission('create')
    else:source=read_doc(doctype,checked(text,name,'实际业务记录'));source.check_permission('read')
    _visible_context(source)
    with current_sources():cfg=control(source.company)
    return dict(active=bool(cfg and cfg.mode=='Required'),clinical_execution_authorized=False,billing_authorized=False)


@business_whitelist(methods=['POST'])
def get_run_status(name):
    access()
    from rehab import optimization_api as api
    api.planner();run=api.read_run(name);active=False
    if run.status=='Applied':return dict(active=False,already_applied=True)
    with current_sources():
        for company in sorted({api._order(r.rehab_order,planning=True).company for r in run.requests}):
            cfg=control(company);active|=bool(cfg and cfg.mode=='Required')
    return dict(active=active,clinical_execution_authorized=False,billing_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def preview_run(name,expected_modified,request_id,risk_acknowledged=0,accept_feasible=0,confirmed=False):
    access();checked(consent,confirmed);actor_lock();key=request_key('insurance-plan-preview',request_id);signature=digest([name,expected_modified,risk_acknowledged,accept_feasible])
    from rehab import optimization_api as api
    doc,assignments=api._prepare_apply(name,expected_modified,risk_acknowledged,accept_feasible)
    if assignments is None:return dict(active=False,already_applied=True,groups=[])
    return _preview_batch(api._action_proposals(doc,assignments),key,signature)


def _preview_batch(documents,key,signature):
    from rehab.insurance_action_sources import collect_batch
    compiled=collect_batch(documents);unique={r['fingerprint']:r for r in compiled.values()};groups=[];signature=digest([signature,len(unique)])
    for index,result in enumerate(unique.values()):
        part=digest([key,index]);existing=frappe.db.get_value(TYPES['check'],{'request_key':part},['name','request_digest'],as_dict=True)
        if existing:
            if existing.request_digest!=signature:frappe.throw('同一批次预核验请求不能改换方案或版本。')
            c,v,current=read(existing.name);groups.append(project(c,v,current))
        else:
            c=persist(result,part,signature);groups.append(project(c,result['value'],True))
    return dict(active=bool(groups),groups=groups,clinical_execution_authorized=False,billing_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def preview_transfer(name,expected_modified,assigned_to,request_id,mode='single',reason='',therapy_team=None,confirmed=False,expected_assignment_token=None):
    access();checked(consent,confirmed);actor_lock();key=request_key('insurance-transfer-preview',request_id)
    signature=digest([name,expected_modified,assigned_to,mode,reason,therapy_team,expected_assignment_token])
    from rehab.scheduling_api import _prepare_transfer
    prepared,_=_prepare_transfer(name,expected_modified,assigned_to,mode,reason,therapy_team,expected_assignment_token)
    return _preview_batch([d for d,_ in prepared],key,signature)


def project(d,v,current):
    ack=frappe.db.get_value(TYPES['ack'],{'insurance_check':d.name,'actor':frappe.session.user},['name','event_time','reason'],as_dict=True)
    if not ack and current and d.status=='Risk':
        previous=frappe.db.sql('select a.name,a.event_time,a.reason from `tabRehab Insurance Action Ack` a join `tabRehab Insurance Action Check` c on c.name=a.insurance_check where c.actor=%s and c.fingerprint=%s and c.status=%s and a.actor=c.actor and a.fingerprint=c.fingerprint order by a.creation desc limit 1',(frappe.session.user,d.fingerprint,'Risk'),as_dict=True)
        if previous:ack=previous[0]
    uses=frappe.get_all(TYPES['use'],filters={'insurance_check':d.name},fields=['source_type','source_name','event_time'],order_by='creation desc,name desc',limit_page_length=21)
    result=clinical_result(v);findings=result.pop('findings');risks=[f for f in findings if f['status'] in ('Risk','Unknown')]
    batch=v.get('batch_context');batch={k:batch[k] for k in ('group_index','group_count','intent_count','target_intent_count')} if batch else None
    return dict(document={k:d.get(k) for k in ('name','company','patient','actor','event_time','source_type','source_name','stage','status')},result=result,findings=findings[:20],finding_count=len(findings),risks=risks[:20],risk_count=len(risks),source_current=current,acknowledgement=ack,uses=uses[:20],uses_has_more=len(uses)>20,can_acknowledge=current and d.status=='Risk' and not ack,batch=batch,clinical_execution_authorized=False,billing_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def preview(doctype,name,action,request_id,values=None,confirmed=False):
    access();checked(consent,confirmed);actor_lock();key=request_key('insurance-action-preview',request_id);signature=digest([doctype,name,action,values])
    found=frappe.db.get_value(TYPES['check'],{'request_key':key},['name','request_digest'],as_dict=True)
    if found:
        if found.request_digest!=signature:frappe.throw('同一预核验请求不能改换原生操作或内容。')
        d,v,current=read(found.name);return dict(**project(d,v,current),reused=True,active=True)
    doc=proposal(doctype,name,action,values)
    with current_sources():result=collect_action(doc)
    if result is None:return dict(active=False,scope='本机构尚未启用此实时医保校验；原生业务条件仍须校验。',clinical_execution_authorized=False,billing_authorized=False)
    d=persist(result,key,signature);return dict(**project(d,result['value'],True),reused=False,active=True)


@business_whitelist(methods=['POST'])
def get_record(name):return project(*read(name))


@business_whitelist(methods=['POST'])
def get_findings(name,page_number=1,kind='all'):
    if kind not in ('all','risks'):frappe.throw('请选择全部条件或风险条件。')
    d,v,_=read(name,recompute=False);p=checked(page,page_number);rows=clinical_result(v)['findings'];start=(p-1)*20
    if kind=='risks':rows=[f for f in rows if f['status'] in ('Risk','Unknown')]
    return dict(rows=rows[start:start+20],page=p,total=len(rows),has_more=len(rows)>start+20,source_current=None,current_recheck_performed=False,clinical_execution_authorized=False)


@business_whitelist(methods=['POST'])
@atomic
def acknowledge(name,reason,request_id,confirmed=False):
    access();checked(consent,confirmed);actor_lock();d,v,current=read(name)
    if not current or d.status!='Risk':frappe.throw('仅可由本人确认本次仍一致的提示级风险，阻断或过时回执不能确认。')
    reason=checked(text,reason,'本次实际风险确认说明',2000);key=request_key('insurance-action-ack',request_id);signature=digest([d.name,d.fingerprint,reason]);identity=digest([d.name,frappe.session.user])
    found=frappe.db.get_value(TYPES['ack'],{'request_key':key},['name','request_digest'],as_dict=True)
    if found:
        if found.request_digest!=signature:frappe.throw('同一确认请求不能改换回执或原说明。')
        return dict(name=found.name,reused=True,clinical_execution_authorized=False,billing_authorized=False)
    if frappe.db.exists(TYPES['ack'],{'identity_key':identity}):frappe.throw('已保留本人对本回执的确认，请勿重复登记。')
    ack=frappe.get_doc(dict(doctype=TYPES['ack'],company=d.company,patient=d.patient,actor=frappe.session.user,event_time=now_datetime(),fingerprint=d.fingerprint,insurance_check=d.name,reason=reason,request_key=key,request_digest=signature,identity_key=identity))
    with screening_operation('insurance-action'):ack.insert(ignore_permissions=True)
    return dict(name=ack.name,reused=False,clinical_execution_authorized=False,billing_authorized=False)
