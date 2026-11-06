"""Explicit synthetic native history on the isolated V11 QA site only.

Seeds a scheduled (never executed) service. Native policy, applicability,
funding and history/check APIs remain real; no fake payloads or CA evidence.
"""
import json
import uuid
import frappe


def create():
    assert frappe.local.site == 'test_rehab_v11_20261106'
    assert frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from frappe.utils import today, add_days, now_datetime
    from rehab import insurance_api as config, insurance_case_api as cases, funding_api as funding
    from rehab import insurance_history_api as history, insurance_check_api as checks
    from rehab.scheduling_rules import scheduling_operation
    from rehab.patient_portal_rules import canonical
    key='QA_V11_INS_'+uuid.uuid4().hex[:10]
    frappe.set_user('Administrator')
    template=frappe.get_doc('Rehab Insurance Policy','ao8ph54rnn')
    p=json.loads(template.content_json);company=p['company'];entry=p['catalog'][0]
    department=p['rules'][0]['params']['departments'][0]
    reviewer='v11_setup_reviewer@example.invalid'
    assert frappe.db.exists('User',reviewer), 'Run the common isolated QA professional fixture first.'
    clinical_reviewer=frappe.db.get_value('Rehab Order','RHB-ORD-2026-02850','clinical_reviewer')
    room=frappe.db.get_value('Rehab Treatment Task','8f8p9ildlm','room')
    patient=frappe.get_doc(dict(doctype='Patient',first_name=key,sex='Male')).insert(ignore_permissions=True)
    admission=frappe.get_doc(dict(doctype='Inpatient Record',patient=patient.name,company=company,medical_department=department,
        status='Admitted',scheduled_date=today(),admitted_datetime=today()+' 00:00:00')).insert(ignore_permissions=True)
    frappe.db.set_value('Patient',patient.name,'inpatient_record',admission.name)
    prescription=dict(schema='rehab-prescription-v1',duration_min=20,duration_max=40,period_kind='Calendar',period_days=1,period_limit=2,
        gap_minutes=15,weekdays=list(range(7)),equipment='Optional',risk=dict(disposition='Clear',assessed_at=str(now_datetime()),
        checks=[dict(key='qa_synthetic',label='Explicit QA synthetic review; never clinical guidance',result='Clear',finding='')],precautions=''))
    order=frappe.get_doc(dict(doctype='Rehab Order',patient=patient.name,company=company,care_setting='Inpatient',inpatient_record=admission.name,
        therapy_type=entry['therapy_type'],clinical_department=department,clinical_reviewer=clinical_reviewer,sessions_planned=2,start_date=today(),end_date=add_days(today(),2),
        frequency='QA source only',clinical_notes='QA synthetic scheduled history, never executed',prescription_json=canonical(prescription))).insert(ignore_permissions=True)
    # Native persisted scheduled seed, explicitly synthetic. No end/accept/charge action.
    with scheduling_operation('schedule'):
        task=frappe.get_doc(dict(doctype='Rehab Treatment Task',rehab_order=order.name,patient=patient.name,patient_name=patient.patient_name,company=company,
            department=department,therapy_type=entry['therapy_type'],room=room,assigned_to=reviewer,scheduled_by='Administrator',status='Scheduled',
            starts_at=today()+' 10:00:00',ends_at=today()+' 10:30:00',clinical_notes_snapshot='QA synthetic scheduled source',
            request_key=key+'_schedule',request_payload_digest=__import__('hashlib').sha256(key.encode()).hexdigest())).insert(ignore_permissions=True)
    def approve(api,kind,value):
        frappe.set_user('Administrator')
        result=getattr(api,'create_'+kind)(value,key+'_'+kind)
        name=result['document']['name'];doc=frappe.get_doc(result['document'].get('doctype') or {'policy':'Rehab Insurance Policy','scope':'Rehab Insurance Scope','case':'Rehab Insurance Case'}[kind],name)
        getattr(api,'submit_'+kind)(name,str(doc.modified),reviewer,True)
        frappe.set_user(reviewer);doc.reload()
        getattr(api,'review_'+kind)(name,str(doc.modified),'approve','Explicit independent QA source review, not payer approval',True)
        frappe.set_user('Administrator');return name
    p.update(title=key+' rule',valid_from=today(),valid_to=add_days(today(),30),review_due_on=add_days(today(),20),source_reference='Explicit isolated synthetic policy, no real reimbursement policy')
    p['rules']=[dict(key='qa_quantity',title='QA explicit synthetic risk threshold',kind='max_units',entries=[entry['key']],stages=['Schedule'],severity='Warn',
        params=dict(period='CalendarDay',time_basis='Service',include_planned=True,maximum='0.5',financial_basis='NotApplicable'))]
    policy=approve(config,'policy',p)
    native_policy=frappe.get_doc(dict(doctype='Patient Insurance Policy',patient=patient.name,insurance_payor=p['payor'],policy_number=key,policy_expiry_date=add_days(today(),60),date=today())).insert(ignore_permissions=True)
    native_policy.submit()
    contract=frappe.get_doc(dict(doctype='Insurance Payor Contract',insurance_payor=p['payor'],company=company,is_active=1,start_date=today(),end_date=add_days(today(),60),posting_date=today())).insert(ignore_permissions=True)
    contract.submit()
    scope=approve(cases,'scope',dict(schema='rehab-insurance-scope-v1',company=company,title=key+' scope',source_reference='QA synthetic source scope',valid_from=today(),valid_to=add_days(today(),30),review_due_on=add_days(today(),20),bindings=[dict(payor=p['payor'],jurisdiction=p['jurisdiction'],policy_anchor=policy)]))
    case=approve(cases,'case',dict(schema='rehab-insurance-case-v1',company=company,patient=patient.name,episode_type='Inpatient Record',episode=admission.name,mode='Insured',jurisdiction=p['jurisdiction'],scope=scope,insurance_policy=native_policy.name,contract=contract.name,valid_from=today(),valid_to=add_days(today(),2),reference='QA synthetic native policy, contract and admission'))
    value=dict(schema='rehab-funding-binding-v1',company=company,patient=patient.name,rehab_order=order.name,insurance_case=case,valid_from=today(),valid_to=add_days(today(),2),reference='QA actual native source association')
    binding=funding.create('binding',value,key+'_binding')['document']['name'];doc=frappe.get_doc('Rehab Funding Binding',binding)
    funding.submit('binding',binding,str(doc.modified),reviewer,True);frappe.set_user(reviewer);doc.reload()
    funding.review('binding',binding,str(doc.modified),'approve','Independent QA native source binding review',True)
    frappe.set_user('Administrator')
    captured=history.capture('task',task.name,key+'_history',True)['document']['name']
    check=checks.run(captured,key+'_check',True)['document']['name']
    result=dict(company=company,policy=policy,check=check,patient=patient.name,admission=admission.name,order=order.name,task=task.name,setup_reviewer=reviewer)
    return result
