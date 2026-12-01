"""Read diagnosis and recorded clinical risk without inferring a safety decision."""
from rehab.function_access import business_whitelist
import frappe
from frappe.model import get_permitted_fields
from rehab import patient_center_api as pc
from rehab.clinical_api import _page,_text
from rehab.prescription_rules import normalize


@business_whitelist(methods=['POST'])
def get_risk(patient,encounter='current',episode=None,page=1):
    pc.access();person=pc.patient_doc(patient);page=_page(page)
    _,selected,episode=pc.episode_context(person,_text(encounter,'就诊',160),episode)
    allergy={'available':False,'value':None}
    if frappe.get_meta('Patient').has_field('allergies') and pc.fields_allowed('Patient',{'allergies'}):
        allergy={'available':True,'value':person.get('allergies') or None}
    diagnosis={'available':False,'rows':[],'reason':'请选择具体就诊记录。'}
    if selected:
        dt=selected['kind'];meta=frappe.get_meta(dt);field=meta.get_field('diagnosis')
        childfields=set(get_permitted_fields(field.options,parenttype=dt,user=frappe.session.user,permission_type='read')) if field and field.options else set()
        if not selected.get('source_access',True) or not field or not pc.allowed(dt,{'patient','company','diagnosis'}) or 'diagnosis' not in childfields:
            diagnosis['reason']='当前账号无权读取本次就诊的诊断来源或所需字段。'
        else:
            doc=pc.readable_document(dt,selected['name'])
            if doc and doc.get('patient')==person.name and doc.get('company')==selected['company']:
                diagnosis={'available':True,'rows':[{'diagnosis':r.get('diagnosis')} for r in (doc.get('diagnosis') or []) if r.get('diagnosis')],
                    'reason':None,'source':dt,'name':doc.name}
    fields=['therapy_type','status','prescription_json','requested_by','reviewed_by','reviewed_at','signature_verified']
    rows,available=pc.rows_for(person,selected,'orders',fields=fields,limit=pc.PAGE_SIZE+1,start=(page-1)*pc.PAGE_SIZE,view=True,episode=episode)
    orders=[]
    for row in rows[:pc.PAGE_SIZE]:
        entry={'name':row.name,'therapy_type':row.therapy_type,'status':row.status,'requested_by':row.requested_by,
            'reviewed_by':row.reviewed_by,'reviewed_at':str(row.reviewed_at or ''),'signature_verified':bool(row.signature_verified),'risk':None,'state':'unrecorded'}
        if row.prescription_json:
            try:entry.update(risk=normalize(row.prescription_json)['risk'],state='recorded')
            except (ValueError,TypeError,KeyError):entry['state']='invalid'
        orders.append(entry)
    if selected:
        from rehab.patient_archive_audit import record
        record(person,selected,'diagnosis_risk')
    return dict(allergy=allergy,diagnosis=diagnosis,orders=orders,orders_available=available,page=page,has_more=len(rows)>pc.PAGE_SIZE,
        scope='本次就诊明确关联' if selected else '患者范围；请先选择就诊核对诊断',
        notice='展示来源记录，不自动判定当前风险或替代临床核对；缺失或无权限不能视为无风险。')
