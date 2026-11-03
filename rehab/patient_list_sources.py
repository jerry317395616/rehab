"""Encounter-specific list membership for retained pauses and closed episodes."""
import frappe
from rehab import patient_center_api as pc


def matches_search(person, search):
    search = search.casefold()
    return not search or any(search in str(person.get(key) or '').casefold()
                             for key in ('name', 'patient_name', 'rehab_name_search'))


def care_settings(person, visit):
    """Bedside is evidenced by an authorized linked order, never inferred from a bed."""
    if visit['kind'] == 'Patient Encounter':
        return {'Outpatient'}
    fields = {'patient', 'company', 'inpatient_record', 'patient_encounter', 'care_setting'}
    if not pc.allowed('Rehab Order', fields):
        return {'Inpatient'} if visit.get('source_access', True) else set()
    rows = pc.visible_rows('Rehab Order', {
        'patient': person.name, 'company': visit['company'], 'inpatient_record': visit['name'],
    }, fields=sorted(fields))
    kinds = {row.care_setting for row in rows
             if row.care_setting in ('Inpatient', 'Bedside') and not row.patient_encounter}
    return kinds or ({'Inpatient'} if visit.get('source_access', True) else set())


def status_rows(values, kind):
    """Each returned row has passed the existing private record/source read guards."""
    from rehab import treatment_hold_api as holds
    from rehab import patient_episode_api as episodes
    dt = 'Rehab Treatment Hold' if kind == 'paused' else 'Rehab Patient Episode'
    query = {'status': 'Active' if kind == 'paused' else 'Closed'}
    if values.get('company'):
        query['company'] = values['company']
    names = frappe.get_all(dt, filters=query, pluck='name', order_by='name',
                           limit_page_length=pc.MAX_CANDIDATES + 1)
    if len(names) > pc.MAX_CANDIDATES:
        frappe.throw('暂停或疗程记录超过安全核验范围，请缩小机构范围。')
    result = {}
    for name in names:
        messages = list(getattr(frappe.local, 'message_log', []) or [])
        try:
            if kind == 'paused':
                doc = frappe.get_doc(dt, name)
                person, visit = holds._visit(doc.patient, doc.encounter_key)
                if doc.company != visit['company'] or not holds._can_show(doc):
                    continue
                if visit['kind'] == 'Inpatient Record':
                    from rehab.discharge_status import authoritative_state
                    if authoritative_state(dict(patient=person.name, company=doc.company,
                            care_setting='Inpatient', inpatient_record=visit['name'])) == 'discharged':
                        continue
                # An order-scoped pause cannot be reclassified using a different
                # order in the same visit. Validate both identity and source fields.
                kinds = care_settings(person, visit)
                if doc.rehab_order:
                    if not pc.allowed('Rehab Order', {'patient', 'company', 'care_setting', 'inpatient_record', 'patient_encounter'}):
                        continue
                    order = pc.readable_document('Rehab Order', doc.rehab_order)
                    from rehab.treatment_hold_rules import order_encounter
                    if not order or order.patient != person.name or order.company != doc.company or order_encounter(order) != visit['key']:
                        continue
                    kinds = {order.care_setting}
                scope = '单次任务暂停' if doc.treatment_task else '治疗师范围暂停' if doc.therapist else '项目范围暂停' if doc.rehab_order else '本次就诊暂停'
                row_key = (person.name, visit['key'], '')
            else:
                doc, person, visit = episodes.read_episode(name)
                kinds = care_settings(person, visit)
                scope = '疗程已结束'
                row_key = (person.name, visit['key'], doc.name)
            if values.get('department') and visit.get('department') != values['department']:
                continue
            if values.get('care_setting') and values['care_setting'] not in kinds:
                continue
            person.apply_fieldlevel_read_permissions()
            if not matches_search(person, values.get('search', '')):
                continue
            if row_key not in result:
                result[row_key] = dict(name=person.name, patient_name=person.get('patient_name'),
                    age=pc.age(person.get('dob')), sex=person.get('sex'), tasks={},
                    care_encounter=visit['key'], care_needs_selection=False, encounter_unverified=False,
                    history_encounter=None, list_status=kind, status_scopes=[],
                    _pause_scopes=[], _episode_orders=[],
                    episode_name=doc.name if kind == 'ended' else None,
                    episode_title=doc.title if kind == 'ended' else None)
            if scope not in result[row_key]['status_scopes']:
                result[row_key]['status_scopes'].append(scope)
            if kind == 'paused':
                result[row_key]['_pause_scopes'].append(dict(order=doc.rehab_order,
                    task=doc.treatment_task, therapist=doc.therapist))
            else:
                links = frappe.get_all(episodes.LINK, filters={
                    'episode': doc.name, 'section': 'orders', 'status': 'Active',
                }, pluck='name', limit_page_length=episodes.MAX + 1)
                if len(links) > episodes.MAX:
                    frappe.throw('疗程关联记录过多，请缩小查询范围。')
                for link_name in links:
                    try:
                        link, _, current = episodes.read_link(link_name, doc, allow_stale=True)
                        if current:
                            result[row_key]['_episode_orders'].append(link.source_name)
                    except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError):
                        continue
        except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError):
            # Never disclose whether an unreadable patient, hold or episode exists.
            continue
        finally:
            frappe.local.message_log = messages
    return list(result.values())


def followup_statuses(rows):
    """All visible plans are grouped by the exact native discharge, before paging."""
    fields = {'patient', 'company', 'inpatient_record', 'status'}
    if not pc.allowed('Rehab Followup Plan', fields):
        return None
    patients = sorted({row['name'] for row in rows})
    visits = sorted({row['encounter']['name'] for row in rows if row.get('encounter')})
    if not patients or not visits:
        return {}
    result = {}
    for plan in pc.visible_rows('Rehab Followup Plan', {
        'patient': ['in', patients], 'inpatient_record': ['in', visits],
    }, fields=sorted(fields)):
        result.setdefault((plan.patient, plan.company, plan.inpatient_record), set()).add(plan.status)
    return {key: sorted(value) for key, value in result.items()}


def work_indicators(row):
    """Only explicit visit/course sources count; missing access is never zero."""
    if not row.get('encounter'):
        return dict(last_assessment=None, pending_tasks=None)
    person = pc.patient_doc(row['name'])
    episode = None
    if row.get('episode_name'):
        from rehab.patient_episode_api import selected_sources
        episode = selected_sources(row['episode_name'], row['name'], row['encounter_key'])
    assessments, access = pc.rows_for(person, row['encounter'], 'assessments',
        filters={'status': 'Completed', 'company': row['encounter']['company']}, fields=['submitted_at'], limit=1,
        order='submitted_at desc, name', view=True, episode=episode)
    latest = str(assessments[0].submitted_at) if access and assessments and assessments[0].submitted_at else None
    pending = pc.count_for(person, row['encounter'], 'treatments',
        {'status': ['in', ['Scheduled', 'Accepted']], 'company': row['encounter']['company']}, view=True, episode=episode)
    return dict(last_assessment=latest, pending_tasks=pending)
