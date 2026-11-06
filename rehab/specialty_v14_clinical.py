"""Clinical specialty work attached to the original task and signed order."""
import json

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import specialty_v14_store as store
from rehab.specialty_v14_configuration import DOMAINS, current
from rehab.specialty_v14_inputs import choose, confirm, note, number, obj, when
from rehab.protocol_api import version

TREATMENT = 'Rehab Treatment Task'
ASSESSMENT = 'Rehab Assessment Task'


def source(data, menu, write=False, gate=False):
    store.access(menu)
    doctype = data.get('doctype') or TREATMENT
    if doctype != TREATMENT and not (doctype == ASSESSMENT and menu == '03'):
        store.denied()
    task, order, scope = store.clinical_source(doctype, data.get('task'), data.get('episode') or '', active=gate)
    if write:
        if task.assigned_to != frappe.session.user:
            store.denied('本次实际记录须由原任务指定人员填写。')
        allowed = {'Rehab Therapist', 'Rehab Speech Therapist'} if menu == '03' else {'Rehab Therapist'}
        if not allowed.intersection(store.patient.live_roles()):
            store.denied()
        if doctype == TREATMENT:
            from rehab.care_api import _parents
            task, _, order = _parents(task.name, lock=True)
            if task.assigned_to != frappe.session.user:
                store.denied()
            if gate:
                from rehab.eligibility import assert_authorized_order
                from rehab.treatment_hold_api import assert_allowed, assert_replanned
                from rehab.onsite_api import get_state
                assert_authorized_order(order.name, patient=task.patient, therapy_type=task.therapy_type, company=task.company)
                assert_allowed(order, task.assigned_to, task.name)
                assert_replanned(order, task)
                if not scope['episode']:
                    frappe.throw('请选择原任务明确关联的康复疗程。')
                onsite = get_state(task.name, scope['episode'])
                if not onsite['clinical_ready'] or not onsite.get('identity') or not onsite.get('risk_check'):
                    frappe.throw(onsite['reason'] or '请先在治疗工作站完成身份与风险核验。')
        elif gate and task.status not in {'Assigned', 'In Progress'}:
            frappe.throw('评估任务当前不可开展采集。')
    configuration = None
    if menu in DOMAINS:
        therapy = task.get('therapy_type') if doctype == TREATMENT else None
        all_configs = current(menu, task.company)
        options = [item for item in all_configs if item['content']['therapy_type'] == therapy]
        if doctype == ASSESSMENT:
            options = [item for item in all_configs if item['content'].get('assessment_template') == task.assessment_template]
        if len(options) != 1:
            frappe.throw('原任务缺少唯一的已审核专科项目配置。')
        configuration = options[0]
    return task, order, scope, configuration


def record_for(kind, menu, task, scope, data, request, title, status='Draft', *, binding_suffix=()):
    key = [kind, menu, task.name, *binding_suffix]
    previous = store.by_binding(*key, lock=True)
    if previous:
        if previous.owner_actor != frappe.session.user or (previous.episode or '') != scope['episode']:
            store.denied('原记录与当前办理人或疗程不一致。')
        return store.change(previous, request.get('record_modified'), data, 'DraftSaved',
                            statuses={'Draft'}, status=status)
    return store.create(kind, menu, title, data, status=status, binding=key, **scope)


def tcm_preflight(data, request):
    task, order, scope, _ = source(data, '01', True, True)
    from rehab.care_workbench_api import get_workspace
    workspace = get_workspace(task.name)
    confirm(data)
    if not workspace.get('template'):
        frappe.throw('请核对已发布中医模板。')
    fact = dict(order=order.name, order_digest=order.order_digest, template=workspace['template']['name'],
                confirmed_at=str(now_datetime()))
    return record_for('TCMPreflight', '01', task, scope, fact, data, '中医任务核验')


def checked_points(task, order, points):
    from rehab.protocol_permissions import fields_allowed
    from rehab.care_api import _point_snapshots
    from rehab.prescription_rules import normalize
    if not fields_allowed('Rehab Order', {'prescription_json', 'order_digest'}):
        store.denied()
    prescription = normalize(order.prescription_json)
    allowed = {(item['point'], item['side']) for item in prescription.get('specialty', {}).get('points', [])}
    if not isinstance(points, list) or len(points) > 100:
        frappe.throw('穴位选择格式无效。')
    chosen = []
    for item in points:
        obj(item, {'point', 'side'}, {'point', 'side'})
        key = (store.patient.ident(item['point'], '穴位'), choose(item['side'], {'Left', 'Right', 'Midline'}, '侧别'))
        if key not in allowed or key in chosen:
            frappe.throw('穴位及侧别须在本次已确认处方范围内，且不能重复。')
        chosen.append(key)
    source_names = list(dict.fromkeys(point for point, _ in chosen))
    snapshots = _point_snapshots({'fields': [{'key': 'points', 'type': 'Acupoints'}]},
                                 {'points': source_names}, task.company)
    return [dict(point=point, side=side, source=snapshots[point]) for point, side in chosen]


def tcm_points(data, request):
    task, order, scope, _ = source(data, '01', True, True)
    verified = store.by_binding('TCMPreflight', '01', task.name)
    if not verified or store.value(verified)['order_digest'] != order.order_digest:
        frappe.throw('请先核对本次原处方。')
    if frappe.db.exists('Rehab Clinical Record', {'treatment_task': task.name, 'kind': 'TCM', 'docstatus': 1}):
        frappe.throw('本次专项记录已经提交，选穴结果已归档。')
    choices = checked_points(task, order, data.get('points'))
    return record_for('TCMPoints', '01', task, scope, dict(points=choices, order_digest=order.order_digest),
                      data, '穴位及侧别')


def tcm_record(data, request):
    from rehab import care_workbench_api as care
    from rehab.care_catalog import rule
    from rehab.care_rules import point_writeback
    from rehab.execution_api import require_run
    task, order, scope, _ = source(data, '01', True, True)
    workspace = care.get_workspace(task.name)
    current_record = workspace.get('record')
    if not current_record:
        workspace = care.create_record(task.name)
        current_record = workspace['record']
    elif data.get('native_modified') != str(current_record['modified']):
        frappe.throw('原中医记录已变化，请重新核对。')
    fields = workspace['schema']['fields']
    has_points = any(field['type'] == 'Acupoints' for field in fields)
    finalize = data.get('finalize') is True
    chosen = []
    selected = store.by_binding('TCMPoints', '01', task.name)
    if has_points and selected:
        selection = store.value(selected)
        if selection['order_digest'] != order.order_digest:
            frappe.throw('请先核对穴位和处方版本。')
        chosen = checked_points(task, order, [{k: row[k] for k in ('point', 'side')} for row in selection['points']])
        if chosen != selection['points']:
            frappe.throw('穴位字典核验版本已变化，请重新选穴并核对。')
    answers = rule(point_writeback, fields, obj(data.get('answers')), chosen, finalize)
    adverse = data.get('adverse_event')
    if adverse not in (None, '', 'No', 'Yes') or finalize and adverse not in ('No', 'Yes'):
        frappe.throw('请明确本次是否发生不良事件。')
    run = require_run(task, ended=finalize)
    method = care.save_record
    if finalize:
        confirm(data)
        if has_points and not store.by_binding('TCMObservation', '01', task.name):
            frappe.throw('请先填写本次实际观察。')
        method = care.submit_record
    result = method(current_record['name'], str(current_record['modified']), answers,
                    outcome=note(data.get('outcome'), '实际过程', required=False),
                    adverse_event=adverse, adverse_notes=note(data.get('adverse_notes'), '不良事件经过与处置',
                                                            required=finalize and adverse == 'Yes', limit=4000),
                    actual_start=run.actual_start if run else data.get('actual_start'),
                    actual_end=run.actual_end if run else data.get('actual_end'))
    return record_for('TCMRecordLink', '01', task, scope,
                      dict(native_record=result['record']['name'], order_digest=order.order_digest,
                           native_status=result['record']['status'],
                           points=[{key: row[key] for key in ('point', 'side')} for row in chosen
                                   if row['point'] in result['points']]),
                      data, '中医专项记录', 'Recorded' if finalize else 'Draft')


def vital_context(scope):
    kind, name = scope.get('encounter_key').split(':', 1)
    field = 'inpatient_record' if kind == 'ip' else 'encounter'
    return {'patient': scope.get('patient'), 'company': scope.get('company'), field: name, 'docstatus': 1}


def vital_reference(scope, name):
    from rehab.protocol_permissions import fields_allowed
    from rehab.screening_vital_rules import measurement_time
    criteria = vital_context(scope)
    if not fields_allowed('Vital Signs', set(criteria).difference({'docstatus'}) | {'signs_date', 'signs_time', 'owner'}):
        store.denied('当前岗位缺少原生命体征的读取权限。')
    if not frappe.db.exists('Vital Signs', dict(criteria, name=name)):
        store.denied('体征须明确关联本次就诊。')
    doc = frappe.get_doc('Vital Signs', name)
    doc.check_permission('read')
    at = measurement_time(doc.signs_date, doc.signs_time)
    if not at or at > now_datetime():
        return None
    return dict(name=doc.name, measured_at=str(at), owner=doc.owner, source_modified=str(doc.modified))


def vital_choices(scope):
    names = store.patient.quietly(lambda: frappe.get_list('Vital Signs', filters=vital_context(scope),
        pluck='name', order_by='signs_date desc,signs_time desc,name', limit_page_length=50), [])
    result = []
    for name in names:
        vital = store.patient.quietly(lambda: vital_reference(scope, name))
        if vital:
            result.append(vital)
    return result


def tcm_observation(data, request):
    task, order, scope, _ = source(data, '01', True, True)
    from rehab import execution_api as execution
    _, _, run = execution._read(task.name, True)
    if not run:
        frappe.throw('请先核对原治疗执行。')
    content = obj(data.get('observation'), {'occurred_at', 'node', 'reaction', 'handling', 'assessment', 'pain_state', 'vital'},
                  {'occurred_at', 'node', 'reaction'})
    actual = when(content['occurred_at'], '实际观察时间')
    if not run.actual_start or not get_datetime(run.actual_start) <= get_datetime(actual) <= now_datetime():
        frappe.throw('观察须处于本次实际执行时间范围。')
    observation = dict(time=actual, node=note(content['node'], '观察节点', limit=80),
                       reaction=note(content['reaction'], '患者反馈'),
                       handling=note(content.get('handling'), required=False))
    if content.get('pain_state'):
        observation['pain_state'] = choose(content['pain_state'], {'Observed', 'Pending', 'Unable'}, '疼痛评估状态')
    if content.get('vital'):
        ref = vital_reference(scope, store.patient.ident(content['vital'], '原体征'))
        if not ref:
            frappe.throw('所选体征缺少可核验的原测量时间。')
        measured = get_datetime(ref['measured_at'])
        if measured > get_datetime(actual):
            frappe.throw('原体征测量时间晚于本次观察。')
        ref['phase'] = '治疗前参考' if measured < get_datetime(run.actual_start) else '本次实际引用'
        observation['vital'] = ref
    if content.get('assessment'):
        observation['assessment'] = store.clinical.evidence(dict(doctype=ASSESSMENT, name=content['assessment']),
                                                            task.patient, scope['encounter_key'], True)
    narrative = '\n'.join((f"观察时点：{actual} {observation['node']}",
                           f"患者反馈：{observation['reaction']}", f"处理记录：{observation['handling']}"))
    result = execution.observe(task.name, str(run.modified), narrative, request)
    return record_for('TCMObservation', '01', task, scope,
                      dict(observation=observation, native_result=store.patient.serial(result)),
                      data, '实际观察', 'Recorded')


def tcm_evaluation(data, request):
    from rehab import course_api
    task, order, scope, _ = source(data, '01')
    store.require_role('Rehab Physician')
    course = course_api._read(store.patient.ident(data.get('course'), '原中医疗程'))
    if (course.patient, course.company, course.rehab_order) != (task.patient, task.company, order.name):
        store.denied('评估须关联同一患者及原中医疗程。')
    node = store.patient.ident(data.get('node'), '疗效节点')
    result = course_api.create_evaluation(course.name, node)
    current = result['evaluation']
    if result.get('reused') and data.get('evaluation_modified') != str(current['modified']):
        frappe.throw('请重新核对现有节点记录。')
    finalize = data.get('finalize') is True
    if finalize:
        confirm(data)
    value = course_api.save_evaluation(current['name'], str(current['modified']), obj(data.get('observations') or {}),
                                       observed_at=data.get('occurred_at'), clinical_summary=note(data.get('conclusion'), '医师评价', required=finalize),
                                       adverse_event=data.get('adverse_event'), adverse_notes=data.get('adverse_notes') or '',
                                       assessment_task=data.get('assessment'), submit=finalize)
    context = dict(evaluation=store.patient.serial(value),
                   feedback=note(data.get('feedback'), '患者反馈', required=False),
                   next_step=note(data.get('next_step'), '后续意见', required=False))
    return record_for('TCMEvaluation', '01', task, scope, context, data, '中医节点评估',
                      'Recorded' if finalize else 'Draft', binding_suffix=(course.name, node))


def interrupt(data, request):
    from rehab import interruption_api, execution_api
    menu = choose(data.get('menu'), {'01', '02', '03', '05'}, '专科菜单')
    task, _, scope, _ = source(data, menu, True)
    confirm(data)
    _, _, run = execution_api._read(task.name, True)
    if not run:
        frappe.throw('当前任务没有实际执行。')
    occurred = when(data['occurred_at'], '实际中断时间') if data.get('occurred_at') else ''
    if occurred and run.actual_end and get_datetime(occurred) != get_datetime(run.actual_end):
        frappe.throw('实际中断时间须与原执行的已保存时间一致。')
    result = interruption_api.register(task.name, str(run.modified), data.get('receiver'),
                                       note(data.get('reason')), note(data.get('handling'), '实际处置'),
                                       request, amount=data.get('amount'), unit=data.get('unit'),
                                       result=data.get('result'), reaction=data.get('reaction'),
                                       time_mode='Recorded' if occurred else 'Now', actual_end=occurred,
                                       entry_reason=data.get('entry_reason') or '')
    return record_for('InterruptionLink', menu, task, scope, dict(handoff=store.patient.serial(result),
                      event=note(data.get('event'), '事件类别', required=False, limit=80)), data,
                      '原执行中断及交接', 'Recorded')


def activity(data, request):
    menu = choose(data.get('menu'), {'02', '03'}, '专科菜单')
    task, order, scope, config = source(data, menu, True, True)
    domain = choose(config['content']['domain'], {'OT', 'Speech', 'Hand'}, '专业记录类型')
    content = obj(data.get('activity'), {'method', 'cue', 'assistance', 'result', 'next', 'assessment'},
                  {'method', 'result'})
    method = choose(content['method'], config['content']['methods'], '已审核专业方法')
    values = dict(method=method, domain=domain, order_digest=order.order_digest, configuration=config['name'],
                  result=note(content['result'], '实际活动记录'))
    for key in ('cue', 'assistance', 'next'):
        values[key] = note(content.get(key), required=False)
    if content.get('assessment'):
        from rehab.clinical_v8_store import evidence
        original = evidence(dict(doctype=ASSESSMENT, name=content['assessment']), task.patient,
                            scope['encounter_key'], False)
        values['assessment'] = store.patient.serial(original)
    return record_for('SpecialtyActivity', menu, task, scope, values, data, '专项实际记录', 'Recorded')


def prepare_capture(data, request):
    from rehab.specialty_v14_device import capability, availability
    menu = choose(data.get('menu'), {'02', '03'}, '专科菜单')
    task, order, scope, config = source(data, menu, True, True)
    choose(config['content']['domain'], {'PT', 'Hand', 'TonguePressure', 'Swallowing'}, '采集任务')
    confirm(data)
    device = capability(data.get('device'), task.company, menu, lock=True)
    device_values = store.value(device)
    if order and task.get('equipment') != device_values['resource']:
        frappe.throw('设备必须与原任务实际排定的设备一致。')
    mode = choose(data.get('mode'), device_values['modes'], '已验证采集模式')
    if order:
        from rehab.prescription_rules import normalize
        allowed = normalize(order.prescription_json).get('specialty', {}).get('device_modes', [])
        if dict(resource=device_values['resource'], mode=mode) not in allowed:
            frappe.throw('当前设备和模式须在本次已签署处方范围内。')
    method = choose(data.get('method'), config['content']['methods'], '已审核方法')
    availability(device, lock=True)
    for name in store.candidates(dict(kind='ClinicalSession', source_name=task.name,
                                      status=['in', ['Prepared', 'Capturing']])):
        store.denied('原任务已有未结束的采集会话，请继续办理原会话。')
    content = dict(device=device.name, device_digest=device.content_digest, mode=mode, method=method,
                   protocol=device_values['version'], configuration=config['name'], domain=config['content']['domain'],
                   order_digest=order.order_digest if order else None, source_version=str(task.modified))
    return store.create('ClinicalSession', menu, '专科数据采集', content, status='Prepared', **scope)


ACTIONS = {'tcm_preflight': tcm_preflight, 'tcm_points': tcm_points, 'tcm_save': tcm_record,
           'tcm_observe': tcm_observation, 'tcm_evaluate': tcm_evaluation, 'clinical_interrupt': interrupt,
           'activity_save': activity, 'clinical_capture_prepare': prepare_capture}
