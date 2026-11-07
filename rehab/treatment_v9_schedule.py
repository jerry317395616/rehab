"""V9 treatment scheduling, with native hard gates and per-occurrence receipts."""
import json
from datetime import timedelta

import frappe
from frappe.utils import nowdate, get_datetime

from rehab import treatment_v9_store as S
from rehab import scheduling_api as N
from rehab import schedule_workbench_api as B
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.treatment_v9_scheduling_rules import preferences, expand_rows
from rehab.team_lead_scope import planning_read

FIELDS = ('rehab_order', 'assigned_to', 'starts_at', 'ends_at', 'room', 'equipment', 'therapy_team', 'native_appointment')
ACTIONS = {'schedule_preferences', 'schedule_generate', 'schedule_save', 'schedule_adjust', 'schedule_apply',
           'schedule_suggestion_confirm', 'schedule_suggestion_reject'}
SUGGESTION_TITLE = '智能排程调整建议'


def planner():
    B.access()
    if not N._planner():
        S.deny('当前岗位可查看排程，不能修改预约或个人以外的安排。')


def _preference():
    names = frappe.get_all(S.RECORD, filters={'kind': 'SchedulePreference', 'author': frappe.session.user},
                           pluck='name', order_by='modified desc', limit_page_length=1)
    return S.public(S.read(names[0], kind='SchedulePreference')) if names else None


@planning_read
def queue(filters, page):
    B.access()
    from rehab.admin_runtime import schedule_defaults
    defaults=schedule_defaults(filters.get('company'),filters.get('department')) if filters.get('company') else {}
    page_size=filters.get('page_size',defaults.get('page_size',20))
    if type(page_size) is not int or not 1<=page_size<=200:frappe.throw('每页条数须为1至200的整数。')
    view = filters.get('view', 'therapist')
    episode=filters.get('patient_episode') or filters.get('episode') or ''
    episode_orders=None
    if episode:
        patient=filters.get('patient');encounter=filters.get('encounter_key') or filters.get('encounter')
        if not patient or not encounter or encounter=='current':frappe.throw('按疗程排程须明确患者与本次就诊。')
        from rehab.patient_episode_api import selected_sources
        episode_orders=set(selected_sources(episode,patient,encounter)['sources']['orders'])
    if view == 'orders':
        args={k:v for k,v in filters.items() if k in ('date','search','company','department','patient','care_setting','encounter_key','appointment')}
        rows=[]
        for source_page in range(1,27):
            result=B.get_orders(**args,page=source_page)
            rows.extend(row for row in result['orders'] if row.get('status') in ('Awaiting Signature','Authorized') and (episode_orders is None or row['name'] in episode_orders))
            if not result['has_more']:break
        else:frappe.throw('待排来源过多，请缩小患者或机构范围。')
        result.update(orders=rows[(page-1)*page_size:page*page_size],rows=rows[(page-1)*page_size:page*page_size],total=len(rows),page=page,page_size=page_size,has_more=page*page_size<len(rows),display_defaults=defaults)
        return result
    group = {'therapist': 'assigned_to', 'patient': 'patient', 'group': 'therapy_team', 'groups': 'therapy_team',
             'resource': 'equipment', 'resources': 'equipment', 'outpatient': 'assigned_to', 'events': 'assigned_to',
             'hr': 'assigned_to'}.get(view)
    if not group:
        frappe.throw('排程视图无效。')
    args = {k: v for k, v in filters.items() if k in ('date', 'scope', 'status', 'search', 'company', 'department', 'patient', 'area', 'care_setting', 'encounter_key', 'appointment')}
    args['group_by'] = 'room' if filters.get('resource_kind') == 'room' and group == 'equipment' else group
    args['admission_view'] = 'all' if view == 'events' else 'current'
    if view == 'outpatient':
        args['care_setting'] = 'Outpatient'
    board = B.get_board(**args)
    if episode_orders is not None:
        from collections import Counter
        board['tasks']=[r for r in board['tasks'] if r['rehab_order'] in episode_orders]
        for row in board['rows']:row['tasks']=[r for r in row['tasks'] if r['rehab_order'] in episode_orders]
        board['rows']=[row for row in board['rows'] if row['tasks']]
        board['counts']=dict(Counter(r['status'] for r in board['tasks']))
        board['total']=board['displayed']=len(board['tasks'])
        board['empty_slot_note']='当前仅展示所选疗程；空白格不代表可预约，保存时仍核验全部临床和资源占用。'
    from rehab.treatment_workstation_api import staff_name
    for row in board['tasks']:
        row['assigned_to_name'] = staff_name(row.assigned_to)
    for row in board['rows']:
        if row.get('therapist'):
            row['label'] = staff_name(row['therapist'])
    rows = board['tasks']
    if view == 'events':
        rows = [r for r in rows if r.get('admission_state') == 'discharged' or not r.get('execution', {}).get('order_ready')]
    elif view == 'hr':
        rows = [r for r in rows if r.get('hr_replan')]
    result = dict(rows=rows[(page-1)*page_size:page*page_size], total=len(rows), page=page, page_size=page_size,has_more=page*page_size < len(rows),display_defaults=defaults,
                  board=board, preferences=_preference(), can_plan=N._planner(), counts=board.get('counts', {}),
                  date=board['date'], timezone=board['timezone'])
    if view == 'outpatient':
        from rehab.patient_list_api import get_list
        result['reception'] = get_list(mode='outpatient', values={'date': board['date'],
            **{k:v for k,v in filters.items() if k in ('company','department')}}, page=1)
    if filters.get('patient'):
        result.update(_patient_context(filters['patient'], board['date'], filters.get('encounter_key') or 'current',episode))
    return result


@planning_read
def detail(name):
    if frappe.db.exists(S.RECORD, name):
        doc = S.read(name)
        if doc.kind not in ('ScheduleBatch', 'SchedulePreference'):
            frappe.throw('所选记录不是排程结果。')
        return dict(record=S.public(doc))
    value = B.get_context(name)
    from rehab.treatment_workstation_api import get_task
    value.update(get_task(name))
    from rehab.schedule_change_api import get_options
    value['change_options'] = get_options(name)
    value.update(_patient_context(value['task']['patient'], str(value['task']['starts_at'])[:10],
                                  value.get('visit', {}).get('key') or 'current'))
    return value


def _patient_context(patient, day, encounter, episode=''):
    from rehab.protocol_permissions import fields_allowed
    from rehab.native_calendar import appointment_period
    from rehab.patient_risk_api import get_risk
    S.V.P.patient_doc(patient)
    fields = {'patient','company','appointment_date','appointment_time','duration','appointment_based_on_check_in','status'}
    timeline = dict(available=False, rows=[], note='可见临床预约只用于核对；保存时仍核验全部实际占用。')
    if fields_allowed('Patient Appointment', fields):
        values = frappe.get_list('Patient Appointment', filters={'patient':patient,'appointment_date':day},
                                fields=['name',*sorted(fields)], limit_page_length=501)
        if len(values) > 500:
            frappe.throw('当天临床预约过多，请联系医院按来源核对。')
        timeline['available'] = True
        for row in values:
            if row.status in ('Cancelled','Closed','Checked Out','No Show'):
                continue
            doc = S.V.P.readable_document('Patient Appointment',row.name)
            if not doc:
                continue
            period = appointment_period(row)
            if period:
                timeline['rows'].append(dict(name=row.name,source='Patient Appointment',starts_at=str(period[0]),
                    ends_at=str(period[1]),status=row.status,label='临床预约 / 检查占用，具体内容按原预约核对'))
    risk = get_risk(patient,encounter=encounter,episode=episode or None)
    for row in risk.get('orders',[]):
        row['source']='Rehab Order'
        source=N._order(row['name'])
        row['updated_at']=str(source.modified)
    return dict(patient_timeline=timeline,risk_sources=risk)


def _row(value):
    if not isinstance(value, dict) or set(value) - set(FIELDS) - {'expected_order_modified', 'risk_digest', 'expected_modified', 'episode', 'name', 'preview_token', 'job', 'patient', 'ordinal', 'assigned_to_label', 'room_label', 'equipment_label', 'therapy_type', 'patient_name', 'area', 'area_label', 'team_label', 'team_member_alias'}:
        frappe.throw('安排条目含未知字段，请重新核对。')
    return {k: value.get(k) for k in FIELDS}


def _change(row):
    return dict(action='Reschedule', **{k: row.get(k) for k in ('name', 'expected_modified', 'episode', 'starts_at', 'ends_at', 'room', 'equipment', 'therapy_team')})


def _safe(fn):
    messages = list(getattr(frappe.local, 'message_log', []) or [])
    try:
        value = fn()
        return dict(ok=value.get('valid', True), result=value, reason=value.get('reason', ''))
    except (frappe.ValidationError, frappe.PermissionError) as error:
        return dict(ok=False, reason=str(error))
    finally:
        frappe.local.message_log = messages


def _refs(rows, changes=False):
    result = []
    for row in rows:
        dt, name = ('Rehab Treatment Task', row.get('name')) if changes else ('Rehab Order', row.get('rehab_order'))
        S.source(dt, name)
        ref = dict(doctype=dt, name=name)
        if ref not in result:
            result.append(ref)
    return result


def _confirmed(name):
    doc = N._order(name, planning=True)
    if doc.status not in ('Awaiting Signature', 'Authorized') or not doc.reviewed_at:
        frappe.throw('V9 治疗排程只接收已临床确认的医嘱；未确认医嘱请先交医师审核。')
    return doc


def _preview_slot(row):
    _confirmed(row.get('rehab_order'))
    return B.preview_slot(**_row(row))


def preview(action, data):
    planner()
    if action == 'schedule_suggestions':
        from frappe.utils import cint
        from rehab.assessment_api import _query_for

        size = max(1, min(cint(data.get('page_size')) or 20, 100))
        offset = (max(1, cint(data.get('page'))) - 1) * size
        company = _query_for('Company', frappe.session.user).replace('%', '%%')
        filters = f"FROM `tab{S.RECORD}` WHERE kind='ScheduleBatch' AND title=%s AND author=%s AND company IN ({company})"
        args = (SUGGESTION_TITLE, frappe.session.user)
        rows = frappe.db.sql("SELECT name,status,company,creation,modified " + filters
                             + " ORDER BY creation DESC,name LIMIT %s OFFSET %s", (*args, size, offset), as_dict=True)
        return dict(rows=rows, total=frappe.db.sql("SELECT COUNT(*) " + filters, args)[0][0])
    if action == 'schedule_suggestion_detail':
        doc, original = read_suggestion(data.get('name'))
        return suggestion_view(doc, original)
    if action in ('schedule_options', 'schedule_order_options'):
        from rehab.optimization_api import get_order_options
        result = get_order_options(data.get('rehab_order'))
        result['order']['modified'] = str(N._order(data.get('rehab_order')).modified)
        return result
    if action == 'schedule_suggest':
        return B.suggest_slots(**{k: data.get(k) for k in (*FIELDS, 'duration') if k != 'native_appointment'},
                               step=data.get('step', 15))
    if action in ('schedule_slot', 'schedule_candidates', 'schedule_adjust'):
        from rehab.optimization_api import public_diagnostics
        from rehab.optimization_conflicts import competing, distinct

        rows = S.rule(expand_rows, data)
        _refs(rows, action == 'schedule_adjust')
        results = []
        from rehab.schedule_change_api import preview as change_preview
        for index, row in enumerate(rows):
            value = _safe(lambda: change_preview(**_change(row)) if action == 'schedule_adjust' else _preview_slot(row))
            value.update(index=index, row=row)
            if value['ok'] and action != 'schedule_adjust':
                # Intra-batch overlap also blocks a row even though drafts reserve nothing.
                start, end = get_datetime(row['starts_at']), get_datetime(row['ends_at'])
                order = N._order(row['rehab_order'])
                for previous in results:
                    if not previous['ok']:
                        continue
                    other = previous['row']
                    other_order = N._order(other['rehab_order'])
                    conflicts = competing(dict(row, starts_at=start, ends_at=end, patient=order.patient),
                                          dict(other, starts_at=get_datetime(other['starts_at']),
                                               ends_at=get_datetime(other['ends_at']), patient=other_order.patient))
                    if conflicts:
                        value.update(ok=False, reason='本批候选之间存在患者、人员或资源重叠，请调整后重查。',
                                     result={'diagnostics': public_diagnostics(conflicts)})
                        break
            results.append(value)
        diagnostics = [item for row in results for item in (row.get('result') or {}).get('diagnostics', [])]
        return dict(rows=results, ready=sum(r['ok'] for r in results), total=len(results), reservation_created=False,
                    diagnostics=distinct(diagnostics), preview_token=digest(rows),
                    message='候选不占用资源；每次保存重新核对版本、医嘱和资源。')
    frappe.throw('排程预览操作无效。')


def _batch(kind, rows, results, native_refs, company, request, extra=None):
    passed = sum(r['ok'] for r in results)
    status = 'Completed' if passed == len(results) else 'Partial' if passed else 'Failed'
    content = dict(rows=rows, results=results, native_refs=native_refs, operation=kind,
                   successful=passed, failed=len(results)-passed, request=request, **(extra or {}))
    # Native task receipts contain datetime/date objects. Freeze the JSON value
    # before private record validation, not only at the outer API response.
    doc = S.create('ScheduleBatch', '治疗排程办理结果', S.plain(content), company, status=status)
    result = S.public(doc)
    result.update(rows=results, successful=passed, failed=len(results)-passed,
                  message=f'本批 {passed} 项成功、{len(results)-passed} 项未保存；逐条结果已保留。',
                  external_notifications_sent=False, billing_created=False)
    return result, S.refs_for(doc), {}


def read_suggestion(name, lock=False):
    doc = S.read(name, lock, 'ScheduleBatch')
    original = json.loads(doc.content_json)
    if doc.title != SUGGESTION_TITLE or not (original.get('optimizer', {}).get('suggestion') or {}).get('assignments'):
        frappe.throw('没有可核对的排程调整建议。')
    return doc, original


def suggestion_view(doc, original):
    from rehab.optimization_api import get_run

    optimization = get_run(original['optimizer']['run']['name'])
    return dict(S.public(doc, detail=False), suggestion=optimization['suggestion'], diagnostics=optimization['diagnostics'],
                rule=optimization['rule'], policy=optimization['policy'], run=optimization['run'],
                tasks=optimization['tasks'], reservation_created=bool(optimization['tasks']))


def suggestion_decision(action, data):
    from rehab.optimization_api import decide_suggestion

    doc, original = read_suggestion(data.get('name'), True)
    S.version(doc, data.get('expected_modified'))
    if doc.status != 'Ready':
        frappe.throw('本排程建议已办理，请查看原回执。')
    reject = action == 'schedule_suggestion_reject'
    if not reject and data.get('risk_acknowledged') not in (True, 1, '1'):
        frappe.throw('请核对调整建议和暂缓医嘱后再确认。')
    reason = S.rule(S.text, data.get('reason') or '', '处理原因', reject, 2000)
    run = original['optimizer']['run']
    names = decide_suggestion(run['name'], run['modified'], 'Reject' if reject else 'Confirm', reason)
    doc.status = 'Rejected' if reject else 'Completed'
    S.save(doc, 'Suggestion Rejected' if reject else 'Suggestion Confirmed', reason)
    result = suggestion_view(doc, original)
    result.update(message='已驳回调整建议，已保留原因。' if reject else f'已保存 {len(names)} 项建议预约，暂缓医嘱仍留在待排列表。')
    refs = S.refs_for(doc)
    refs.extend(dict(kind='task', name=name) for name in names)
    return result, refs, {}


def command(action, data, request):
    if action == 'schedule_preferences':
        B.access()
        value = S.rule(preferences, {k: v for k, v in data.items() if k not in ('company', 'name', 'expected_modified')})
        for key, dt in (('department', 'Medical Department'), ('area', 'Rehab Treatment Area')):
            if value[key] and not S._visible_link(dt, value[key]):
                S.deny()
        previous = _preference()
        if previous:
            doc = S.read(previous['name'], True, 'SchedulePreference')
            doc.content_json = canonical(value)
            doc.content_digest = digest(value)
            result = S.save(doc, 'Preferences Saved')
        else:
            doc = S.create('SchedulePreference', '个人排程视窗', value, data.get('company') or '', status='Active')
            result = S.public(doc)
        return result, S.refs_for(doc), {}
    planner()
    if action in ('schedule_suggestion_confirm', 'schedule_suggestion_reject'):
        return suggestion_decision(action, data)
    if action == 'schedule_generate':
        from rehab.optimization_api import preview as generate
        requests = data.get('requests')
        if not isinstance(requests, list) or not 1 <= len(requests) <= 30:
            frappe.throw('请选择 1 至 30 条明确医嘱。')
        native_refs = _refs(requests)
        companies = {_confirmed(r['rehab_order']).company for r in requests}
        if len(companies) != 1:
            frappe.throw('同一候选批次只能包含同机构医嘱。')
        # Whole-plan solver retains all hard native constraints and makes no reservations.
        result = generate(requests, data.get('policy'), request, data.get('rule_name'), data.get('rule_version'), suggest=True)
        value = dict(native_refs=native_refs, optimizer=result, requests=requests, policy=result['policy'],
                     rows=result.get('assignments', []), reservation_created=False)
        has_suggestion = bool((result.get('suggestion') or {}).get('assignments'))
        doc = S.create('ScheduleBatch', SUGGESTION_TITLE if has_suggestion else '智能排程候选', S.plain(value),
                       next(iter(companies)), status='Ready' if result.get('assignments') or has_suggestion else 'Failed')
        message = ('已生成排程调整建议，等待人工确认。' if has_suggestion else
                   '已生成排程候选，确认后才会创建预约。' if result.get('assignments') else
                   '本批未生成可预约方案，请核对冲突或缩小范围后重试。')
        return dict(S.public(doc), **result, name=doc.name, reservation_created=False, message=message), S.refs_for(doc), {}
    if action in ('schedule_save', 'schedule_adjust', 'schedule_apply'):
        candidate = None
        if action == 'schedule_apply':
            candidate = S.read(data.get('name'), True, 'ScheduleBatch')
            S.version(candidate, data.get('expected_modified'))
            if candidate.status != 'Ready':
                frappe.throw('本候选已办理，请核对原结果，不可重复创建。')
            original = json.loads(candidate.content_json)
            if candidate.title == SUGGESTION_TITLE:
                frappe.throw('有暂缓医嘱的建议须在调整建议页面明确确认。')
            from rehab.optimization_api import original_orders, read_run
            original_orders(read_run(original['optimizer']['run']['name'], True), True)
            rows = original['rows']
            selected = data.get('selected')
            if selected is not None:
                if not isinstance(selected, list) or any(isinstance(v, bool) or not isinstance(v, int) or v < 0 or v >= len(rows) for v in selected):
                    frappe.throw('候选选择无效。')
                rows = [rows[i] for i in sorted(set(selected))]
        else:
            rows = S.rule(expand_rows, data)
        if not rows:
            frappe.throw('请至少选择一条安排。')
        changes = action == 'schedule_adjust'
        native_refs = _refs(rows, changes)
        sources = [S.source(r['doctype'], r['name'])[0] for r in native_refs]
        companies = {source.company for source in sources}
        if len(companies) != 1:
            frappe.throw('同一批次只能办理同机构安排。')
        if data.get('risk_acknowledged') not in (True, 1, '1'):
            frappe.throw('请逐项核对医嘱风险与本次资源安排。')
        reason = S.rule(S.text, data.get('reason') or '', '安排说明', changes, 2000)
        results = []
        for index, row in enumerate(rows):
            marker = 'v9_schedule_' + str(index)
            frappe.db.savepoint(marker)
            messages = list(getattr(frappe.local, 'message_log', []) or [])
            try:
                if changes:
                    from rehab.schedule_change_api import confirm, preview as change_preview
                    # Native confirm owns transaction retry when called alone.
                    # Check its locked impact here first so an ordinary stale row
                    # remains a row-level failure inside this outer batch.
                    current_impact = change_preview(**_change(row))
                    if row.get('preview_token') != current_impact['preview_token']:
                        frappe.throw('原预约、签到凭据、通知对象或影响范围已变化，请重新核对。', frappe.TimestampMismatchError)
                    item = confirm(**_change(row), preview_token=row.get('preview_token'), reason=reason,
                                   request_id=digest([request, index])[:64], acknowledged=data.get('acknowledged', 0),
                                   targets_confirmed=data.get('targets_confirmed', 0), notice_text=data.get('notice_text', ''))
                    task_name = item['task']
                else:
                    current_order = _confirmed(row.get('rehab_order'))
                    if row.get('expected_order_modified'):
                        S.version(current_order, row['expected_order_modified'])
                    if row.get('risk_digest'):
                        from rehab.optimization_input import risk_digest
                        if row['risk_digest'] != risk_digest(current_order):
                            frappe.throw('当前医嘱风险依据已变化，请重新阅读后预览。')
                    item = N.schedule(**_row(row), notes=reason, risk_acknowledged=1,
                                      request_id=digest([request, index])[:64])
                    task_name = item['task']['name']
                native_refs.append(dict(doctype=N.TASK, name=task_name))
                results.append(dict(index=index, ok=True, task=task_name, result=item,
                                    notification='Queued locally' if changes else 'Not sent'))
            except (frappe.ValidationError, frappe.PermissionError) as error:
                try:
                    frappe.db.rollback(save_point=marker)
                except Exception:
                    # A native contention guard can roll back the entire request.
                    # In that case no earlier row may be reported as saved.
                    frappe.db.rollback()
                    raise error
                results.append(dict(index=index, ok=False, reason=str(error)))
            finally:
                frappe.local.message_log = messages
        if candidate:
            candidate.status = 'Completed' if all(r['ok'] for r in results) else 'Partial' if any(r['ok'] for r in results) else 'Failed'
            S.save(candidate, 'Candidate Applied')
        return _batch(action, rows, results, native_refs, next(iter(companies)), request,
                      dict(candidate=candidate.name if candidate else None,
                           soft_reason=S.rule(S.text,data.get('soft_reason') or '','负荷调整说明',False,2000),
                           soft_rule_version='optimizer-preference-v1' if candidate else None,
                           soft_policy=json.loads(candidate.content_json).get('policy') if candidate else None,
                           hard_rules_overridden=False))
    frappe.throw('排程操作无效。')
