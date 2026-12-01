"""Permission-scoped original financial and signature history for a patient visit."""
from rehab.function_access import business_whitelist, business_functions
import frappe
from frappe.model import get_permitted_fields
from rehab import patient_center_api as pc
from rehab.clinical_api import _page, _text

LIMIT=3000


def context(patient,encounter):
    pc.access();person=pc.patient_doc(patient)
    _,selected=pc.encounter_context(person,_text(encounter,'就诊',160))
    return person,selected


def linked(person,selected,key,fields,episode=None):
    if episode:
        from rehab.patient_episode_api import selected_sources
        resolved=selected_sources(episode,person.name,selected['key'] if selected else 'all')
        rows,available=pc.rows_for(person,selected,key,fields=fields,limit=LIMIT+1,view=True,episode=resolved)
        if len(rows)>LIMIT:frappe.throw('关联来源超过完整核对范围。')
        return rows if available else None
    spec=pc.view_section_scope(person,selected,key)
    if not spec['accessible'] or not pc.allowed(spec['doctype'],set(fields)):
        return None
    return pc.visible_rows(spec['doctype'],spec['filters'],fields=fields)


@business_whitelist(methods=['POST'])
def get_financial_history(patient,encounter='current',page=1,episode=None):
    """Only invoice lines explicitly linked to visible orders or sessions.

    This is not a bill total or a claim that unattributed hospital charges do not exist.
    """
    person,selected=context(patient,encounter);page=_page(page)
    hf={'patient','company','items','posting_date','currency','is_return','return_against','docstatus'}
    cf={'parent','item_code','qty','uom','net_amount','reference_dt','reference_dn','rehab_order','sales_invoice_item'}
    permitted=set(get_permitted_fields('Sales Invoice Item',parenttype='Sales Invoice',user=frappe.session.user,permission_type='read'))
    if not pc.allowed('Sales Invoice',hf) or not cf.issubset(permitted):
        return dict(accessible=False,rows=[],page=page,has_more=False)
    orders=linked(person,selected,'orders',['company'],episode)
    sessions=linked(person,selected,'sessions',['company','rehab_order'],episode)
    if orders is None or sessions is None:return dict(accessible=False,rows=[],page=page,has_more=False)
    order_company={r.name:r.company for r in orders}
    session_order={r.name:(r.rehab_order,r.company) for r in sessions if r.rehab_order in order_company and order_company[r.rehab_order]==r.company}
    invoices=pc.visible_rows('Sales Invoice',{'patient':person.name},fields=sorted(hf-{'items'}),order='posting_date desc, name desc')
    rows=[]
    for invoice in invoices:
        if selected and invoice.company!=selected['company']:continue
        doc=frappe.get_doc('Sales Invoice',invoice.name)
        for item in doc.items or []:
            order=item.get('rehab_order');kind=item.get('reference_dt');ref=item.get('reference_dn')
            if kind=='Therapy Session':
                pair=session_order.get(ref)
                if not pair or pair[1]!=invoice.company or (order and order!=pair[0]):continue
                order=pair[0]
            elif kind or ref:
                # No date or patient-level guesses for unrelated references.
                continue
            if not order or order_company.get(order)!=invoice.company:continue
            rows.append(dict(name=item.name,invoice=invoice.name,posting_date=str(invoice.posting_date or ''),
                currency=invoice.currency,docstatus=invoice.docstatus,is_return=bool(invoice.is_return),
                return_against=invoice.return_against,item_code=item.item_code,qty=str(item.qty),uom=item.uom,
                net_amount=str(item.net_amount),rehab_order=order,session=ref if kind=='Therapy Session' else None,
                original_item=item.get('sales_invoice_item')))
            if len(rows)>LIMIT:frappe.throw('匹配的收费记录过多，请选择具体就诊范围。')
    start=(page-1)*pc.PAGE_SIZE
    from rehab.patient_archive_audit import record
    record(person,selected,'financial')
    return dict(accessible=True,rows=rows[start:start+pc.PAGE_SIZE],page=page,has_more=len(rows)>start+pc.PAGE_SIZE)


@business_whitelist(methods=['POST'])
def get_signature_history(patient,encounter='current',page=1,episode=None):
    """Reuse consent's full participant/source permission checks on each case."""
    person,selected=context(patient,encounter);page=_page(page)
    from rehab import consent_api as consent
    from rehab.consent_sources import filtered_read
    source_sets={}
    for key,dt in [('orders','Rehab Order'),('assessments','Rehab Assessment Task'),('treatments','Rehab Treatment Task')]:
        rows=linked(person,selected,key,['company'],episode)
        if rows is None:return dict(accessible=False,rows=[],page=page,has_more=False)
        source_sets[dt]={r.name for r in rows if not selected or r.company==selected['company']}
    names=frappe.get_all('Rehab Consent Case',filters={'patient':person.name},pluck='name',order_by='issued_at desc,name desc',limit_page_length=LIMIT+1)
    if len(names)>LIMIT:frappe.throw('签署文书过多，请联系管理员按就诊范围核对。')
    out=[]
    for name in names:
        value=filtered_read(lambda:consent.staff_case(name))
        if not value:continue
        case,snapshot,fresh,party=value
        if case.source_name not in source_sets.get(case.source_doctype,set()):continue
        value=consent.result(case,snapshot,fresh,party)
        out.append(dict(name=case.name,title=snapshot.get('title'),status=case.status,issued_at=str(case.issued_at or ''),
            source_doctype=case.source_doctype,source_name=case.source_name,fresh=bool(fresh),
            signature_verified=bool(value['signature_verified']),captures=[dict(party=r.party,actor_name=r.actor_name,
                captured_at=str(r.captured_at or ''),signature_verified=bool(r.signature_verified)) for r in value['captures']]))
    start=(page-1)*pc.PAGE_SIZE
    from rehab.patient_archive_audit import record
    record(person,selected,'signatures')
    return dict(accessible=True,rows=out[start:start+pc.PAGE_SIZE],page=page,has_more=len(out)>start+pc.PAGE_SIZE)


@business_whitelist(methods=['POST'])
def get_audit_history(patient,encounter='current',page=1):
    person,selected=context(patient,encounter);page=_page(page)
    from rehab.permissions import is_manager
    if not (is_manager() or 'Rehab Auditor' in business_functions()):
        return dict(accessible=False,rows=[],page=page,has_more=False)
    if not selected or selected['kind']!='Inpatient Record' or not selected.get('source_access',True):
        frappe.throw('请选择可读取的具体住院记录。',frappe.PermissionError)
    rows=frappe.get_all('Rehab Patient Archive Access',filters={'patient':person.name,'company':selected['company'],
        'encounter_key':selected['key']},fields=['name','actor','accessed_at','section'],
        order_by='accessed_at desc,name desc',start=(page-1)*pc.PAGE_SIZE,limit_page_length=pc.PAGE_SIZE+1)
    from rehab.patient_archive_audit import record
    record(person,selected,'access_log')
    return dict(accessible=True,rows=rows[:pc.PAGE_SIZE],page=page,has_more=len(rows)>pc.PAGE_SIZE)


@business_whitelist(methods=['POST'])
def get_order_signatures(patient,encounter='current',page=1,episode=None):
    person,selected=context(patient,encounter);page=_page(page)
    fields=['company','therapy_type','status','signature_verified','signature_provider','signature_reference','signed_by','signed_at']
    orders=linked(person,selected,'orders',fields,episode)
    if orders is None:return dict(accessible=False,rows=[],page=page,has_more=False)
    rows=[dict(name=r.name,therapy_type=r.therapy_type,status=r.status,signature_verified=bool(r.signature_verified),
        signature_provider=r.signature_provider,signature_reference=r.signature_reference,signed_by=r.signed_by,
        signed_at=str(r.signed_at or '')) for r in orders if not selected or r.company==selected['company']]
    start=(page-1)*pc.PAGE_SIZE
    from rehab.patient_archive_audit import record
    record(person,selected,'order_signatures')
    return dict(accessible=True,rows=rows[start:start+pc.PAGE_SIZE],page=page,has_more=len(rows)>start+pc.PAGE_SIZE)
