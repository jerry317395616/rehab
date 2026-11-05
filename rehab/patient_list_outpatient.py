"""Native outpatient list sources, each with its own visit/appointment identity."""
import frappe
from frappe.utils import nowdate
from rehab import patient_center_api as pc
from rehab.assessment_api import _visible_link
from rehab.patient_list_outpatient_rules import compose, checkin, appointment_slot

AP_FIELDS = {'patient', 'company', 'appointment_date', 'department', 'inpatient_record', 'emergency_record', 'status', 'docstatus'}
PE_FIELDS = {'patient', 'company', 'encounter_date', 'medical_department', 'inpatient_record', 'emergency_record', 'status', 'docstatus'}
SLOT_FIELDS = {'appointment_time', 'duration', 'appointment_based_on_check_in'}


def sources(values):
    day = values.get('date') or nowdate()
    result = {}
    for dt, required, date_field, department in (
        ('Patient Encounter', PE_FIELDS, 'encounter_date', 'medical_department'),
        ('Patient Appointment', AP_FIELDS, 'appointment_date', 'department')):
        if not pc.allowed(dt, required) or (dt == 'Patient Encounter' and day > nowdate()):
            result[dt] = []
            continue
        optional = set()
        if dt == 'Patient Encounter' and pc.allowed(dt, {'appointment'}):optional.add('appointment')
        if dt == 'Patient Appointment':
            if pc.allowed(dt, SLOT_FIELDS):optional.update(SLOT_FIELDS)
            if pc.allowed(dt, {'therapy_type'}):optional.add('therapy_type')
        query = {date_field: day, 'docstatus': ['!=', 2]}
        for key in ('company', 'department'):
            if values.get(key):query[department if key == 'department' else key] = values[key]
        rows = pc.visible_rows(dt, query, fields=sorted(required | optional), order='name')
        result[dt] = [r for r in rows if not r.get(department) or _visible_link('Medical Department', r[department])]
    return result


def patients(values):
    from rehab.patient_list_sources import matches_search
    day = values.get('date') or nowdate()
    data = sources(values)
    appointments = {r.name: r for r in data['Patient Appointment']}
    rows = []
    people = {}
    for source in compose(data['Patient Encounter'], data['Patient Appointment'], day):
        patient = source['patient']
        if patient not in people:
            person = pc.patient_doc(patient);person.apply_fieldlevel_read_permissions();people[patient] = person
        person = people[patient]
        search=values.get('search','').casefold()
        if not matches_search(person,search) and not any(search in str(source.get(k) or '').casefold() for k in ('encounter','appointment')):continue
        ap = appointments.get(source['appointment'])
        state = checkin(ap.status if ap else None)
        if values.get('checkin') and state['group'] != values['checkin']:continue
        slot = appointment_slot(ap) if ap and SLOT_FIELDS.issubset(ap) else dict(
            state='unavailable' if ap else 'none', label='预约时段未获授权' if ap else '无原生预约', starts_at=None, ends_at=None)
        project = ap.get('therapy_type') if ap else None
        if project and not _visible_link('Therapy Type', project):project = None
        schedule_available=bool(source['encounter'] or pc.allowed('Rehab Treatment Task',{'native_appointment'}))
        rows.append(dict(name=person.name, patient_name=person.get('patient_name'), age=pc.age(person.get('dob')), sex=person.get('sex'),
            tasks={}, care_encounter='pe:' + source['encounter'] if source['encounter'] else None,
            care_needs_selection=False, history_encounter=None, encounter_unverified=not source['encounter'],
            outpatient_source=source, appointment_status=state['label'], appointment_slot=slot, appointment_project=project,
            schedule_available=schedule_available,
            schedule_notice='' if schedule_available else '接诊关联待核对；当前岗位未获授权核对预约与康复任务的关联，请先查看原始预约。'))
    return rows
