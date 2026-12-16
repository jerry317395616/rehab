"""Actual execution, operating snapshots, performance and report generation."""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

import frappe
from frappe.utils import get_datetime, getdate, now_datetime

from rehab import operations_v13_store as S
from rehab.assessment_rules import digest
from rehab.treatment_hold_rules import order_encounter
from rehab.protocol_permissions import fields_allowed

RUN = 'Rehab Treatment Execution'
TASK = 'Rehab Treatment Task'
RUN_FIELDS = ('patient', 'company', 'treatment_task', 'rehab_order', 'episode', 'encounter_key',
              'actor', 'status', 'actual_start', 'actual_end')
TASK_FIELDS = ('patient', 'company', 'department', 'equipment', 'therapy_type', 'rehab_order', 'status')
ANALYST = ('Rehab Manager', 'Rehab Operations Analyst')
PERFORMANCE = ('Rehab Manager', 'Rehab Performance Reviewer')
REPORTER = ('Rehab Manager', 'Rehab Report Operator')
DEFINITIONS = [
    dict(metric='独立患者', unit='人', source='Rehab Treatment Execution', rule='按原患者编号去重，限当期有效结束执行'),
    dict(metric='实际就诊', unit='人次', source='原就诊标识', rule='按患者与就诊组合去重，跨组不可相加'),
    dict(metric='有效治疗', unit='次', source='Rehab Treatment Execution', rule='按实际结束时间归期，每个原执行仅计一次'),
    dict(metric='已入账净额', unit='原回执币种', source='HIS 最终费用与冲正回执', rule='按入账业务日和币种统计，不计待回执'),
]
REPORTS = {'patient': '患者与疗程报表', 'equipment': '设备利用率报表', 'finance': '费用日报', 'performance': '工作量报表'}
REPORT_COLUMNS = ('patients', 'encounters', 'executions')


def period(data, maximum=366):
    try:
        start, end = (getdate(S.text(data.get(key), key, 10)) for key in ('start', 'end'))
    except (TypeError, ValueError, frappe.ValidationError):
        frappe.throw('请输入有效的起止日期。')
    if end < start or (end - start).days >= maximum or end > now_datetime().date():
        frappe.throw(f'结束不得早于开始或晚于今天，单次范围最多 {maximum} 天。')
    return start.isoformat(), end.isoformat()


def execution(name, lock=False):
    from rehab.execution_api import _read
    from rehab.patient_episode_api import read_episode, visit
    from rehab.patient_center_api import patient_doc
    original = frappe.get_doc(RUN, name)
    task, order, run = _read(original.treatment_task, lock)
    if not run or run.name != original.name:
        S.deny('原执行不再对应唯一授权治疗任务。')
    if (run.company, run.patient, run.rehab_order) != (task.company, task.patient, task.rehab_order):
        frappe.throw('实际执行与原任务身份不一致。')
    if order_encounter(order) != run.encounter_key:
        S.deny('原执行与医嘱就诊不一致。')
    visit(patient_doc(run.patient), run.encounter_key, run.company)
    if run.episode:
        episode, _, _ = read_episode(run.episode)
        if (episode.company, episode.patient, episode.encounter_key) != (run.company, run.patient, run.encounter_key):
            frappe.throw('原疗程与本次执行的就诊不一致。')
    return run, task


def bounded(doctype, filters, fields=('name',), limit=3000, order_by='name'):
    if not fields_allowed(doctype, set(fields)) or not frappe.has_permission(doctype, 'read'):
        S.deny('当前岗位缺少完整的原始记录字段权限。')
    found = frappe.get_list(doctype, filters=filters, fields=list(fields), limit_page_length=limit+1, order_by=order_by)
    if len(found) > limit:
        frappe.throw('原始来源超过完整在线范围，请缩小统计时段或科室。')
    return found


def actual(company, department, start, end):
    until = getdate(end) + timedelta(days=1)
    from rehab.assessment_api import _query_for
    task_scope = _query_for(TASK, frappe.session.user)
    where = ' and t.department=%s' if department else ''
    params = [company, start+' 00:00:00', str(until)+' 00:00:00']
    if department:
        params.append(department)
    rows = frappe.db.sql(f"""select r.name from `tab{RUN}` r join `tab{TASK}` t on t.name=r.treatment_task
        where r.company=%s and r.status='Ended' and r.actual_end>=%s and r.actual_end<%s
        {where} and t.name in ({task_scope}) order by r.name limit 3001""", params, as_dict=True)
    if len(rows) > 3000:
        frappe.throw('实际执行超过完整在线范围，请缩小统计时段或科室。')
    result = []
    for row in rows:
        run, task = execution(row.name)
        if (department and task.department != department) or not start <= str(run.actual_end)[:10] <= end:
            continue
        if not (S._visible_link('Medical Department', task.department) and
                S.in_scope(frappe.session.user, 'Medical Department', task.department)):
            continue
        result.append(dict(name=run.name, task=task.name, patient=run.patient, episode=run.episode,
                           encounter=run.encounter_key, actor=run.actor, department=task.department,
                           project=task.therapy_type, device=task.equipment, start=str(run.actual_start),
                           end=str(run.actual_end), modified=str(run.modified)))
    return result


def charges(company, department, start, end):
    from rehab import billing_v11_store as billing
    if not billing.policy.can('report', company, department) or not frappe.db.table_exists(billing.RECORD):
        return dict(available=False, reason='当前范围缺少已授权的 HIS 费用或冲正来源。', totals=[], lines=[])
    filters = {'company': company, 'kind': ['in', ['Fee', 'Refund']]}
    if department:
        filters['department'] = department
    ids = frappe.get_all(billing.RECORD, filters=filters, pluck='name', limit_page_length=5001)
    if len(ids) > 5000:
        frappe.throw('费用来源超过完整在线范围，须缩小科室。')
    totals = defaultdict(lambda: [Decimal(0), Decimal(0)])
    lines, unresolved = [], 0
    for name in ids:
        fee = billing.read(name)
        body = billing.value(fee)
        final = body.get('result') or {}
        business_day = str(body.get('business_date') or fee.creation)[:10]
        if fee.status not in ('Posted', 'Reversed'):
            unresolved += int(start <= business_day <= end and fee.status in ('Unknown', 'Pending Receipt', 'Blocked', 'Approved'))
            continue
        posted_on = str(final.get('occurred_at', ''))[:10]
        if not start <= posted_on <= end:
            continue
        currency = body['currency']
        amount = abs(Decimal(str(body['amount'])))
        index = int(fee.kind == 'Refund')
        totals[currency][index] += amount
        lines.append(dict(name=name, type=fee.kind, currency=currency, amount=str(amount),
                          receipt=final.get('provider_receipt'), posted_on=posted_on, execution=body.get('execution')))
    provider = billing_v11_provider_status()
    return dict(available=provider == 'Ready' and not unresolved,
                reason='存在待核对回执。' if unresolved else ('HIS 费用接口待接入。' if provider != 'Ready' else ''),
                unresolved=unresolved, lines=lines,
                totals=[dict(currency=c, posted=str(v[0]), reversed=str(v[1]), net=str(v[0]-v[1])) for c,v in sorted(totals.items())])


def billing_v11_provider_status():
    from rehab.billing_v11_provider import status
    return status()['his']


def summarize(runs):
    by_day, by_project, by_actor, by_device, by_department = (Counter() for _ in range(5))
    settings = Counter()
    for run in runs:
        by_day[run['end'][:10]] += 1
        by_project[run['project']] += 1
        by_actor[run['actor']] += 1
        if run['device']:
            by_device[run['device']] += 1
        by_department[run['department']] += 1
        settings['住院' if run['encounter'].startswith('ip:') else '门诊'] += 1
    return dict(patients=len({r['patient'] for r in runs}), encounters=len({(r['patient'], r['encounter']) for r in runs}),
                executions=len(runs), days=dict(sorted(by_day.items())), projects=dict(by_project),
                people=dict(by_actor), devices=dict(by_device), departments=dict(by_department), settings=dict(settings))


def certified_finance(company, department, args, start, end):
    result = charges(company, department, start, end)
    if not result['available']:
        return result
    source = args.get('reconciliation')
    if not source:
        return dict(result, available=False, reason='须选择已独立确认的同范围日终对账报告。')
    from rehab.billing_v11_store import read, value
    from rehab.billing_v11_reconciliation import local_rows
    report = read(source, kind='ReconciliationReport')
    body = value(report)
    params = body['original']['parameters']
    if (report.status != 'Completed' or (report.company, report.department or '') != (company, department or '') or
            (params['starts_on'],params['ends_on'],params['basis']) != (start,end,'Posting Date') or
            not body['original']['statement']['complete'] or digest(local_rows(params)) != body['current_digest']):
        return dict(result, available=False, reason='所选对账报告范围不一致或原回执已变化，须先完成新复核。')
    return dict(result, reconciliation=report.name, reconciliation_digest=report.content_digest)


def snapshot_body(company, department, args, category='patient'):
    start, end = period(args)
    runs = actual(company, department, start, end)
    finance = certified_finance(company, department, args, start, end) if category == 'finance' else None
    body = dict(start=start, end=end, category=category, rows=runs, metrics=summarize(runs),
                finance=finance, cutoff=str(now_datetime()), definition='V13-实际执行-1')
    if category == 'equipment':
        from rehab.operations_v13_capacity import device_efficiency
        body['equipment']=device_efficiency(company,department,start,end)['rows']
    return body


def authorized_content(doc):
    from rehab.role_scope import require_report
    require_report(doc.company,doc.department)
    content = S.value(doc)
    for row in content.get('rows', []):
        run, task = execution(row['name'])
        if (run.company, run.patient, task.department) != (doc.company, row['patient'], row['department']):
            S.deny('冻结明细的患者或科室已变更，请重新核对授权。')
    if content.get('execution'):
        execution(content['execution'])
    for equipment in content.get('equipment',[]):
        item = S.native('Rehab Resource',equipment['name'],('company','department'))
        if item.company != doc.company or doc.department and item.department != doc.department:
            S.deny('原设备授权范围已变化。')
    if content.get('finance'):
        from rehab.billing_v11_store import read
        if content['finance'].get('reconciliation'):
            report = read(content['finance']['reconciliation'], kind='ReconciliationReport')
            if report.content_digest != content['finance']['reconciliation_digest']:
                frappe.throw('原对账报告摘要已变化。')
        for line in content['finance']['lines']:
            read(line['name'])
    return content


def overview(company, department, args):
    start, end = period(args, 62)
    runs = actual(company, department, start, end)
    metrics = summarize(runs)
    dates = [(getdate(end)-timedelta(days=day)).isoformat() for day in range(6,-1,-1)]
    history = actual(company, department, dates[0], (getdate(start)-timedelta(days=1)).isoformat()) if dates[0] < start else []
    daily = summarize([*history, *runs])['days']
    finance = None
    if billing_v11_provider_status() == 'Ready':
        finance = charges(company,department,start,end)
    return dict(start=start, end=end, metrics=metrics, cutoff=str(now_datetime()), refreshed_at=str(now_datetime()),
                definitions=DEFINITIONS, source_digest=digest(runs), source_count=len(runs), finance=finance,
                trend={day:daily.get(day,0) for day in dates})


def drill(company, department, args):
    start, end = period(args, 62)
    runs = actual(company, department, start, end)
    if args.get('source_digest') != digest(runs):
        frappe.throw('实时来源已变化，请刷新原总览后再钻取。')
    return runs


def freeze(company, department, args):
    S.require(*ANALYST)
    start, end = period(args, 31)
    if getdate(end) >= now_datetime().date():
        frappe.throw('统计日尚未结束，不能生成经营日结。')
    body = snapshot_body(company, department, args, 'finance')
    if not body['finance']['available']:
        frappe.throw(body['finance']['reason'])
    key = digest(['Snapshot', company, department, start, end, body['rows'], body['finance']])
    existing = frappe.db.get_value(S.RECORD, {'identity_key': key}, 'name')
    if existing:
        return S.public(S.read('09/01', existing))
    if args.get('original'):
        original = S.read('09/01', args['original'], 'Snapshot', True)
        before = S.value(original)
        if (original.company, original.department, before['start'], before['end']) != (company, department, start, end):
            frappe.throw('复核版须沿用原日结的范围和日期。')
        body['original'] = original.name
        body['reason'] = S.text(args.get('reason'), '补回执复核依据', 2000)
    return S.public(S.create('Snapshot', f'{end} 经营日结', company, department, 'Sealed', body, key=key))


def policy(company, department, args, kind):
    S.require(*ANALYST)
    body = dict(title=S.text(args.get('title'), '名称'), reason=S.text(args.get('reason'), '依据', 2000))
    if kind == 'MetricPolicy':
        body['definitions'] = DEFINITIONS
        reviewer = S.reviewer(args.get('reviewer'), '09/01', company, department, *ANALYST)
        return S.public(S.create(kind, body['title'], company, department, 'Pending Review', body, reviewer=reviewer))
    seconds = int(args.get('seconds', 30))
    if not 10 <= seconds <= 300:
        frappe.throw('轮播间隔须为 10 到 300 秒。')
    body['seconds'] = seconds
    body['panels'] = ['实时运营', '治疗趋势', '设备使用']
    return S.public(S.create(kind, body['title'], company, department, 'Active', body))


def review(section, args, allowed, approve_state):
    doc = S.read(section, args['name'], lock=True)
    S.version(doc, args.get('modified'))
    S.state(doc, 'Pending Review')
    S.reviewed_by(doc, *allowed)
    reason = S.text(args.get('reason'), '本次审批依据', 2000)
    decision = args.get('decision')
    if decision not in ('Approve', 'Return') or args.get('confirmed') is not True:
        frappe.throw('请核对本次结论与依据后确认。')
    body = authorized_content(doc)
    body['review'] = dict(decision=decision, reason=reason, at=str(now_datetime()), actor=frappe.session.user)
    return S.public(S.update(doc, approve_state if decision == 'Approve' else 'Returned', body, decision, reason))


def attendance(company, args):
    start, end = period(args, 92)
    if not frappe.db.table_exists('Attendance') or not frappe.has_permission('Attendance', 'read'):
        return dict(available=False, rows=[], reason='当前没有可读的权威考勤来源。')
    attendance_fields = ('name', 'employee', 'attendance_date', 'status', 'shift')
    rows = bounded('Attendance', {'company': company, 'docstatus': 1, 'attendance_date': ['between', [start, end]]}, attendance_fields)
    runs = actual(company, args.get('department'), start, end)
    counts = Counter((r['actor'], r['end'][:10]) for r in runs)
    result = []
    for row in rows:
        if not S._visible_link('Employee', row.employee):
            continue
        employee = S.native('Employee', row.employee, ('user_id', 'employee_name'))
        if args.get('department') and not any(user == employee.user_id for user, day in counts):
            continue
        result.append(dict(**row, staff=employee.employee_name, executions=counts[employee.user_id, str(row.attendance_date)]))
    return dict(available=True, rows=result)


def attribution(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 20:
        frappe.throw('请逐人填写绩效比例。')
    result = {}
    for item in raw:
        user = S.text(item.get('user'), '人员', 140)
        percent = item.get('percent')
        if type(percent) is not int or not 1 <= percent <= 100 or user in result:
            frappe.throw('人员不能重复，比例须为 1 至 100 的整数。')
        result[user] = percent
    if sum(result.values()) != 100:
        frappe.throw('绩效归属合计须为 100%。')
    return result


def allocation(company, department, args):
    S.require(*PERFORMANCE)
    frappe.db.sql('select name from `tabMedical Department` where name=%s for update', department)
    run, task = execution(args['execution'], True)
    if (run.company, task.department) != (company, department) or run.status != 'Ended':
        frappe.throw('只可对本科室已结束的真实执行申请绩效调整。')
    day = str(run.actual_end)[:10]
    closed = overlapping_period(company,department,day)
    if closed and args.get('supplement_of') != closed.name:
        frappe.throw('本期已封存，须明确引用最新原封存版本提交补充审批。')
    proposed = attribution(args.get('allocations'))
    allowed = {run.actor}
    task = S.native(TASK, task.name, ('therapy_team',))
    if task.therapy_team:
        team = S.native('Rehab Therapy Team', task.therapy_team, ('company', 'department', 'members'))
        if (team.company, team.department) == (company, department):
            allowed.update(r.therapist for r in team.members if str(r.valid_from) <= day and
                           (not r.valid_to or day <= str(r.valid_to)))
    if not proposed.keys() <= allowed:
        frappe.throw('归属人员须为原执行人或该执行日期有效的原治疗组成员。')
    for user in proposed:
        if not S.staff(user) or not S._visible_link('Company', company, user) or not S._visible_link('Medical Department', department, user):
            S.deny('归属人员缺少机构或科室授权。')
    current = current_allocation(run)
    reviewer = S.reviewer(args.get('reviewer'), '09/02', company, department, *PERFORMANCE)
    reason = S.text(args.get('reason'), '绩效调整依据', 2000)
    body = dict(execution=run.name, clinical_actor=run.actor, actual_end=day, before=current, after=proposed,
                source_modified=str(run.modified), reason=reason, policy='V13-绩效归属-1',
                supplement_of=closed.name if closed else None)
    return S.public(S.create('Allocation', f'{run.name} 归属调整', company, department, 'Pending Review', body,
                             RUN, run.name, reviewer))


def current_allocation(run):
    names = frappe.db.sql(f"""select name from `tab{S.RECORD}` where kind='Allocation' and source_name=%s
                             and status='Approved' order by modified desc,name desc limit 1 lock in share mode""", run.name)
    return S.value(S.read('09/02', names[0][0]))['after'] if names else {run.actor: 100}


def overlapping_period(company, department, start, end=None):
    rows = frappe.db.sql(f"""select name from `tab{S.RECORD}` where company=%s and department=%s
        and kind='PeriodClose' and status='Sealed' order by creation desc,name desc limit 1001 lock in share mode""",
        (company,department))
    if len(rows)>1000:
        frappe.throw('封存版本超过完整在线核对范围。')
    for (name,) in rows:
        doc = S.read('09/02', name, 'PeriodClose')
        body = S.value(doc)
        if body['start'] <= (end or start) and start <= body['end']:
            return doc
    return None


def review_allocation(args):
    original = S.read('09/02', args['name'], 'Allocation')
    frappe.db.sql('select name from `tabMedical Department` where name=%s for update', original.department)
    run, _ = execution(original.source_name, True)
    doc = S.read('09/02', original.name, 'Allocation', True)
    body = S.value(doc)
    if args.get('decision') == 'Approve' and (body['source_modified'] != str(run.modified) or
                                            body['before'] != current_allocation(run)):
        frappe.throw('原执行或绩效归属已变化，须重新申请。')
    return review('09/02', args, PERFORMANCE, 'Approved')


def workload(company, department, args, _runs=None):
    start, end = period(args, 92)
    cutoff=get_datetime(args['cutoff']) if args.get('cutoff') else None
    if cutoff and (cutoff.tzinfo or str(cutoff)[:10]!=end or cutoff>now_datetime()):
        frappe.throw('工作量截止时点须属于结束日，且不能晚于当前时间。')
    # _runs is an internal, already-authorized result of actual(), never an API argument.
    runs = actual(company, department, start, end) if _runs is None else [dict(r) for r in _runs if start<=r['end'][:10]<=end]
    if cutoff:runs=[r for r in runs if get_datetime(r['end'])<=cutoff]
    scores = defaultdict(lambda: Decimal(0))
    for row in runs:
        run = frappe._dict(name=row['name'], actor=row['actor'])
        row['allocations'] = current_allocation(run)
        for user, share in row['allocations'].items():
            scores[user] += Decimal(share)/100
    nursing = Counter();nursing_facts=[]
    if frappe.has_permission('Rehab Nursing Task', 'read'):
        fields = ('name', 'patient', 'treatment_task', 'completed_by', 'completed_at', 'department')
        filters = {'company': company, 'status': 'Completed',
                   'completed_at': ['between', [start+' 00:00:00', str(getdate(end)+timedelta(days=1))+' 00:00:00']]}
        if department:
            filters['department'] = department
        for row in bounded('Rehab Nursing Task', filters, fields):
            if row.completed_by and start <= str(row.completed_at)[:10] <= end and (not cutoff or get_datetime(row.completed_at)<=cutoff):
                nursing[row.completed_by] += 1
                nursing_facts.append(dict(name=row.name,actor=row.completed_by,at=str(row.completed_at),department=row.department))
    assessments = Counter();assessment_facts=[]
    if frappe.has_permission('Rehab Assessment Task','read'):
        filters = {'company': company, 'status': 'Completed',
                   'submitted_at': ['between',[start+' 00:00:00',str(getdate(end)+timedelta(days=1))+' 00:00:00']]}
        if department:
            filters['department'] = department
        for row in bounded('Rehab Assessment Task', filters, ('name','submitted_by','submitted_at','department')):
            if row.submitted_by and start <= str(row.submitted_at)[:10] <= end and (not cutoff or get_datetime(row.submitted_at)<=cutoff) and (
                not row.department or S.in_scope(frappe.session.user,'Medical Department',row.department)):
                assessments[row.submitted_by] += 1
                assessment_facts.append(dict(name=row.name,actor=row.submitted_by,at=str(row.submitted_at),department=row.department))
    from rehab.treatment_workstation_api import staff_name
    summaries = [dict(name=user, staff=staff_name(user), performance=str(scores[user]), nursing=nursing[user], assessments=assessments[user])
                 for user in sorted(scores.keys() | nursing.keys() | assessments.keys())]
    return dict(start=start, end=end, runs=runs, summaries=summaries, metrics=summarize(runs),assessment_facts=assessment_facts,nursing_facts=nursing_facts,
                nursing_available=frappe.has_permission('Rehab Nursing Task', 'read'),assessment_available=frappe.has_permission('Rehab Assessment Task','read'), rule='V13-绩效归属-1')


def workload_view(company,department,args):
    # A display search must never narrow the source used to seal a full period.
    result=workload(company,department,args)
    term=S.text(args.get('search',''),'人员检索词',limit=100,required=False).casefold()
    if term:
        result['summaries']=[row for row in result['summaries'] if term in (row['name']+' '+row['staff']).casefold()]
        selected={row['name'] for row in result['summaries']}
        result['runs']=[row for row in result['runs'] if row['actor'] in selected or selected.intersection(row['allocations'])]
        result['metrics']=summarize(result['runs'])
    return result


def seal_period(company, department, args):
    S.require(*PERFORMANCE)
    start, end = period(args, 92)
    deadline = getdate(S.text(args.get('deadline'), '异议截止日期', 10))
    wait = max(0, int(frappe.conf.get('rehab_v13_performance_dispute_days', 5)))
    if deadline < getdate(end)+timedelta(days=wait) or deadline >= now_datetime().date():
        frappe.throw('统计期和异议期均结束后才可封存。')
    # A shared department lock serializes sealing against creating/reviewing an adjustment.
    frappe.db.sql('select name from `tabMedical Department` where name=%s for update', department)
    pending = list(S.rows('09/02', company, department, ('Allocation', 'AttendanceIssue')))
    for item in pending:
        body = S.value(S.read('09/02', item['name']))
        if start <= body.get('actual_end', '') <= end and item['status'] in ('Pending Review', 'Open', 'Returned'):
            frappe.throw('本周期仍有未处理归属或考勤异议。')
    body = workload(company, department, args)
    body.update(rows=body.pop('runs'), deadline=str(deadline))
    existing_period = overlapping_period(company,department,start,end)
    if existing_period and args.get('original') != existing_period.name:
        frappe.throw('已有重叠封存版本，须沿原封存范围办理补充版。')
    if args.get('original'):
        previous = S.read('09/02', args['original'], 'PeriodClose')
        prior = S.value(previous)
        if (previous.company, previous.department, prior['start'], prior['end']) != (company, department, start, end):
            frappe.throw('补充版须保留原封存范围。')
        body.update(original=previous.name, reason=S.text(args.get('reason'), '补充封存依据', 2000))
    key = digest(['PeriodClose', company, department, body])
    existing = frappe.db.get_value(S.RECORD, {'identity_key': key}, 'name')
    return S.public(S.read('09/02', existing) if existing else
                    S.create('PeriodClose', f'{start} 至 {end} 工作量封存', company, department, 'Sealed', body, key=key))


def report(company, department, args):
    S.require(*REPORTER)
    category = args.get('category')
    if category not in REPORTS:
        frappe.throw('请选择报表类别。')
    start, end = period(args, 92)
    group = args.get('group') or 'day'
    if group not in ('day', 'department', 'project', 'device'):
        frappe.throw('请选择受支持的报表分组。')
    params = dict(category=category, start=start, end=end, group=group)
    columns = args.get('columns') or list(REPORT_COLUMNS)
    if not isinstance(columns,list) or any(x not in REPORT_COLUMNS for x in columns) or len(set(columns))!=len(columns):
        frappe.throw('报表字段选择超出受支持的授权列。')
    params['columns'] = columns
    if category == 'finance' and args.get('reconciliation'):
        params['reconciliation'] = S.text(args['reconciliation'], '原对账报告', 140)
    source = args.get('snapshot')
    if source:
        original = S.read('09/01', source, 'Snapshot')
        content = authorized_content(original)
        if (original.company, original.department, content['start'], content['end']) != (company, department, start, end):
            frappe.throw('报表必须沿用所选快照的机构、科室和日期。')
        params['snapshot'] = source
    prior = args.get('original')
    if prior:
        previous = S.read('09/03', prior, 'Report')
        S.state(previous, 'Failed')
        if (previous.company, previous.department, S.value(previous)['parameters']) != (company, department, params):
            frappe.throw('重试须沿用原参数和快照。')
    key = digest(['Report', company, department, frappe.session.user, params, prior])
    current = frappe.db.get_value(S.RECORD, {'identity_key': key}, 'name')
    if current:
        doc = S.read('09/03', current, 'Report', True)
        if doc.status in ('Queued', 'Complete'):
            return S.public(doc, body=False)
        # Keep failed and cancelled attempts as historical evidence.
        doc.identity_key = None
        S.update(doc, doc.status, S.value(doc), '结束当前生成标识')
    doc = S.create('Report', REPORTS[category], company, department, 'Queued',
                   dict(parameters=params, original=prior, queued_at=str(now_datetime())), key=key)
    enqueue_report(doc)
    return S.public(doc, body=False)


def enqueue_report(doc):
    frappe.enqueue('rehab.operations_v13_metrics.build_report', name=doc.name, actor=doc.author,
                   queue=frappe.conf.get('rehab_operations_queue') or 'long',
                   enqueue_after_commit=True, job_id='rehab-v13-report-'+doc.name, deduplicate=True)


def recover_reports():
    if not frappe.db.table_exists(S.RECORD) or frappe.conf.get('pause_scheduler'):
        return
    for doc in frappe.get_all(S.RECORD, filters={'kind': 'Report', 'status': 'Queued'},
                              fields=['name', 'author'], limit_page_length=100):
        enqueue_report(doc)


def build_report(name, actor):
    frappe.set_user(actor)
    doc = S.read('09/03', name, 'Report')
    if doc.author != actor or doc.status != 'Queued':
        return
    payload = S.value(doc)
    args = payload['parameters']
    failure = None
    try:
        if args.get('snapshot'):
            content = authorized_content(S.read('09/01', args['snapshot'], 'Snapshot'))
        elif args['category'] == 'performance':
            content = workload(doc.company, doc.department, args)
            content['rows'] = content.pop('runs')
        else:
            content = snapshot_body(doc.company, doc.department, args, args['category'])
        if args['category'] == 'finance' and not (content.get('finance') or {}).get('available'):
            failure = (content.get('finance') or {}).get('reason') or '原财务快照不完整。'
    except (frappe.PermissionError, frappe.ValidationError, frappe.DoesNotExistError):
        failure = '原始来源不可读取、缺失或尚未完成核对。请核对原业务后沿原参数重试。'
    doc = S.read('09/03', name, 'Report', True)
    if doc.status != 'Queued':
        return
    if failure:
        S.update(doc, 'Failed', dict(payload, reason=failure), '来源核对失败', failure)
    else:
        S.update(doc, 'Complete', dict(payload, **content), '报表生成完成')


def cancel_report(args):
    doc = S.read('09/03', args['name'], 'Report', True)
    S.state(doc, 'Queued')
    S.version(doc, args.get('modified'))
    if doc.author != frappe.session.user or args.get('confirmed') is not True:
        S.deny('仅原申请人可取消报表任务。')
    return S.public(S.update(doc, 'Cancelled', S.value(doc), '取消生成'), body=False)


def attendance_issue(company, department, args):
    S.require(*PERFORMANCE)
    original = S.native('Attendance', args['attendance'], ('employee','company','attendance_date','status'))
    if original.company != company or original.docstatus != 1:
        frappe.throw('须选择本机构已提交的原权威考勤。')
    employee = S.native('Employee', original.employee, ('user_id','department'))
    if not employee.user_id:
        frappe.throw('原考勤未关联康复账号。')
    day = str(original.attendance_date)
    relevant = actual(company,department,day,day)
    if department and not any(r['actor']==employee.user_id for r in relevant):
        S.deny('原考勤人员不在本次科室对照范围内。')
    frappe.db.sql('select name from `tabMedical Department` where name=%s for update', department)
    reviewer = S.reviewer(args.get('reviewer'), '09/02', company, department, *PERFORMANCE)
    body = dict(actual_end=day, employee=employee.name, original_status=original.status,
                difference=S.text(args.get('reason'), '实际考勤差异与待核对说明', 2000))
    return S.public(S.create('AttendanceIssue', '权威考勤差异核对', company, department, 'Pending Review',
                             body, 'Attendance', original.name, reviewer))


def review_attendance(args):
    doc = S.read('09/02', args['name'], 'AttendanceIssue')
    original = S.native('Attendance', doc.source_name, ('company','employee','attendance_date','status'))
    if original.company != doc.company or original.docstatus != 1:
        frappe.throw('原权威考勤状态已变化。')
    frappe.db.sql('select name from `tabMedical Department` where name=%s for update', doc.department)
    return review('09/02',args,PERFORMANCE,'Closed')
