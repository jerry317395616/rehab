"""Explicit read context for schedule navigation; never creates or authorizes care."""
import frappe
from frappe.utils import getdate, nowdate
from rehab import patient_center_api as pc
from rehab.assessment_api import _visible_link
from rehab.patient_list_outpatient import AP_FIELDS, PE_FIELDS
from rehab.patient_list_outpatient_rules import eligible


def projected_admission(patient, key):
    """An assigned order can expose its own identifier, not native visit facts."""
    if not key.startswith('ip:') or not key[3:]:frappe.throw('住院关联不可读取。',frappe.PermissionError)
    fields={'patient','company','care_setting','inpatient_record','patient_encounter'}
    if not pc.allowed('Rehab Order',fields):frappe.throw('住院关联不可读取。',frappe.PermissionError)
    orders=pc.visible_rows('Rehab Order',{'patient':patient,'inpatient_record':key[3:],
        'patient_encounter':['is','not set'],'care_setting':['in',['Inpatient','Bedside']]},fields=sorted(fields))
    companies={row.company for row in orders}
    # Internal consistency only. Do not return the hidden source's owner,
    # status, dates, department or occupancy to the caller.
    source=frappe.db.get_value('Inpatient Record',key[3:],['patient','company','docstatus'],as_dict=True)
    if not orders or len(companies)!=1 or not source or source.patient!=patient or source.company not in companies or source.docstatus==2:
        frappe.throw('住院关联不可核实或超出授权范围。',frappe.PermissionError)
    return dict(key=key,name=key[3:],kind='Inpatient Record',company=source.company,source_access=False)


def resolve(patient='', encounter_key='', appointment='', date=None):
    if not encounter_key and not appointment:return None
    patient=pc._text(patient,'患者',140);encounter_key=pc._text(encounter_key,'就诊',145);appointment=pc._text(appointment,'预约',140)
    person=pc.patient_doc(patient)
    try:day=str(getdate(date or nowdate()))
    except (ValueError,TypeError,OverflowError):frappe.throw('排程日期无效。')
    visit=None;ap=None
    if encounter_key:
        if encounter_key.startswith('pe:'):
            if not pc.allowed('Patient Encounter',PE_FIELDS):frappe.throw('未获授权核对本次门诊来源。',frappe.PermissionError)
            doc=pc.readable_document('Patient Encounter',encounter_key[3:])
            if not doc or doc.patient!=patient or day>nowdate() or not eligible(doc.as_dict(),'encounter',day):frappe.throw('本次门诊状态或日期已变化，请重新查询。')
            visit=dict(key=encounter_key,name=doc.name,kind='Patient Encounter',company=doc.company)
            if doc.medical_department and not _visible_link('Medical Department',doc.medical_department):frappe.throw('接诊科室不可读取。',frappe.PermissionError)
        else:
            messages=list(getattr(frappe.local,'message_log',[]) or [])
            try:_,visit=pc.encounter_context(person,encounter_key)
            except frappe.PermissionError:
                frappe.local.message_log=messages
                visit=projected_admission(patient,encounter_key)
            if not visit or visit['key']!=encounter_key:frappe.throw('本次就诊不可读取。',frappe.PermissionError)
    if appointment:
        if not pc.allowed('Patient Appointment',AP_FIELDS):frappe.throw('未获授权核对所选预约。',frappe.PermissionError)
        ap=pc.readable_document('Patient Appointment',appointment)
        if not ap or ap.patient!=patient or not eligible(ap.as_dict(),'appointment',day):frappe.throw('预约不属于当前患者或状态、日期已变化。',frappe.PermissionError)
        if ap.department and not _visible_link('Medical Department',ap.department):frappe.throw('预约科室不可读取。',frappe.PermissionError)
        if visit:
            if visit['kind']!='Patient Encounter' or visit['company']!=ap.company or not pc.allowed('Patient Encounter',{'appointment'}):
                frappe.throw('预约与本次就诊不一致。',frappe.PermissionError)
            if doc.appointment!=ap.name:frappe.throw('预约与本次接诊没有明确关联。',frappe.PermissionError)
    company=visit['company'] if visit else ap.company
    if not _visible_link('Company',company):frappe.throw('机构不可读取。',frappe.PermissionError)
    return dict(patient=patient,company=company,encounter_key=encounter_key,appointment=appointment,date=day,
        label='本次就诊 '+visit['name'] if visit else '本次预约 '+appointment,
        source_access=visit.get('source_access',True) if visit else True,
        care_setting='Outpatient' if not visit or visit['kind']=='Patient Encounter' else '')


def order_names(context):
    if not context:return None
    if not context['encounter_key']:return []
    fields={'patient','company','care_setting','inpatient_record','patient_encounter'}
    if not pc.allowed('Rehab Order',fields):frappe.throw('未获授权读取医嘱的本次就诊关联。',frappe.PermissionError)
    key=context['encounter_key'];is_op=key.startswith('pe:')
    query={'patient':context['patient'],'company':context['company'],
        'patient_encounter' if is_op else 'inpatient_record':key[3:],
        'inpatient_record' if is_op else 'patient_encounter':['is','not set'],
        'care_setting':'Outpatient' if is_op else ['in',['Inpatient','Bedside']]}
    return [r.name for r in pc.visible_rows('Rehab Order',query,fields=sorted(fields))]


def task_filters(context):
    if not context:return {}
    if context['encounter_key']:return {'rehab_order':['in',order_names(context) or ['__no_visible_visit_orders__']]}
    if not pc.allowed('Rehab Treatment Task',{'native_appointment'}):frappe.throw('未获授权读取任务的原生预约关联。',frappe.PermissionError)
    # The native link is protected from generic Desk filtering. Resolve only
    # bounded identifiers after the explicit field guard; callers still query
    # these names through normal row/document permission checks before returning
    # any task, count, resource, or clinical fact.
    names=frappe.get_all('Rehab Treatment Task',filters={'patient':context['patient'],
        'company':context['company'],'native_appointment':context['appointment']},pluck='name',
        limit_page_length=pc.MAX_CANDIDATES+1)
    if len(names)>pc.MAX_CANDIDATES:frappe.throw('预约关联任务超过核验范围，请联系管理员核对。')
    return {'name':['in',names or ['__no_visible_appointment_tasks__']]}
