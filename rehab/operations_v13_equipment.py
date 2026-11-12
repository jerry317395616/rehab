"""Device lifecycle and maintenance using the native scheduling safety gates."""
from contextvars import ContextVar

import frappe
from frappe.utils import get_datetime, now_datetime

from rehab import equipment_api as E
from rehab import equipment_workbench_api as W
from rehab import operations_v13_store as S
from rehab.assessment_rules import digest
from rehab.equipment_rules import equipment_operation

DEVICE = ('Rehab Manager', 'Rehab Equipment Operator')
ENGINEER = ('Rehab Manager', 'Rehab Device Engineer')
RESOURCE = 'Rehab Resource'
ASSET_FIELDS = ('company', 'asset_name', 'status', 'disposal_date', 'available_for_use_date')
_release = ContextVar('v13_verified_equipment_release', default=False)


def device(name, section='10/01', lock=False):
    doc = E.resource(name, lock)
    S.scope(section, doc.company, doc.department)
    return doc


def asset(name, company):
    doc = S.native('Asset', name, ASSET_FIELDS)
    if doc.company != company or doc.docstatus != 1 or doc.disposal_date:
        frappe.throw('请选择同机构已提交且未处置的原生资产。')
    return doc


def intake_data(args):
    body = {key: S.text(args.get(key), label, 140) for key, label in (
        ('code', '资产编码'), ('title', '设备名称'), ('serial', '设备序列号'), ('identifier', '设备标识'),
        ('vendor', '厂家'), ('model', '型号'), ('firmware', '固件版本'), ('asset', '原生资产'),
        ('area', '安装位置'))}
    body['evidence'] = S.text(args.get('evidence'), '入库验收依据', 2000)
    return body


def duplicates(body):
    # One native metadata row serializes all physical identity claims, including
    # concurrent intakes for different companies.
    found = []
    for key in ('code', 'serial', 'identifier'):
        field = {'code': 'device_code_key', 'serial': 'serial_key', 'identifier': 'device_identifier_key'}[key]
        names = frappe.db.sql(f'select name from `tab{S.RECORD}` where {field}=%s lock in share mode',
                              digest(body[key].casefold()), pluck=True)
        for name in names:
            doc = frappe.get_doc(S.RECORD, name)
            visible = S._visible_link('Company', doc.company) and S._visible_link('Medical Department', doc.department)
            found.append(dict(field=key, existing=doc.source_name if visible else None))
    if frappe.db.exists(RESOURCE, {'asset': body['asset']}):
        found.append(dict(field='asset', existing=None))
    legacy = frappe.db.get_value(RESOURCE, {'resource_type':'Equipment','display_label':body['code']}, 'name')
    if legacy and not any(row['field']=='code' for row in found):
        found.append(dict(field='code',existing=legacy if S._visible_link(RESOURCE,legacy) else None))
    return found


def intake(company, department, args):
    S.require(*DEVICE)
    E.manager()
    body = intake_data(args)
    asset(body['asset'], company)
    area = S.native('Rehab Treatment Area', body['area'], ('company', 'department', 'enabled'))
    if (area.company, area.department) != (company, department) or not area.enabled:
        frappe.throw('安装位置须属于本机构和科室，并处于启用状态。')
    frappe.db.sql('select name from tabDocType where name=%s for update', S.RECORD)
    conflict = duplicates(body)
    if conflict:
        return dict(blocked=True, conflicts=conflict, message='设备身份重复，保留原资产和当前登记输入。')
    with equipment_operation('bind'):
        resource = frappe.get_doc(dict(doctype=RESOURCE, resource_type='Equipment', resource_name=body['title'],
                                       display_label=body['code'], company=company, department=department,
                                       area=body['area'], asset=body['asset'], enabled=0,
                                       equipment_vendor=body['vendor'], equipment_model=body['model'],
                                       equipment_serial=body['serial'], equipment_identifier=body['identifier'])).insert()
    doc = S.create('Intake', body['title'], company, department, 'Awaiting Activation', body, RESOURCE, resource.name)
    doc.device_code_key = digest(body['code'].casefold())
    doc.serial_key = digest(body['serial'].casefold())
    doc.device_identifier_key = digest(body['identifier'].casefold())
    with S.controlled():
        doc.save(ignore_permissions=True)
    return S.public(doc)


def device_queue(company, department, args, section='10/01'):
    queue = W.get_queue(company, department, args.get('search', ''), args.get('queue', 'all'),
                        args.get('page', 1), args.get('starts_at'), args.get('ends_at'))
    for row in queue['rows']:
        doc = device(row['name'], section)
        retired = frappe.db.exists(S.RECORD, {'kind': 'Retirement', 'source_name': doc.name, 'status': 'Retired'})
        info = frappe.db.get_value(S.RECORD, {'kind': 'Intake', 'source_name': doc.name}, ['name','status'], as_dict=True)
        row['asset_state'] = '已报废' if retired else '在用' if doc.enabled else '停用'
        if info and info.status == 'Awaiting Activation':
            row['asset_state'] = '待启用'
        row['online'] = '未核验'
        row['code'] = doc.display_label
        row['area'] = doc.area if S._visible_link('Rehab Treatment Area', doc.area) else None
        row['schedule_state'] = '可安排' if row['available'] else '不可安排'
    return queue


def update_category(args):
    from rehab.project_equipment import category_reference, resource_categories
    S.require(*DEVICE)
    E.manager()
    doc = device(args["device"], lock=True)
    doc.check_permission("write")
    E.check_version(doc, args["expected_modified"])
    category = args.get("equipment_category")
    doc.equipment_category = category_reference(category) if category is not None else None
    doc.save()
    return {"device": doc.name, "equipment_category": resource_categories([doc])[doc.name]}


def create_category(args):
    from rehab.project_equipment import TYPE
    S.require(*DEVICE)
    E.manager()
    label = S.text(args.get("label"), "设备类型名称", 100)
    doc = frappe.get_doc({"doctype": TYPE, "equipment_type_name": label})
    doc.insert()
    return {"equipment_category": doc.name}


def detail(name, section):
    resource = device(name, section)
    result = W.get_context(resource.name)
    from rehab.project_equipment import resource_categories
    result["resource"].update(
        configured_category=resource.get("equipment_category"),
        equipment_category=resource_categories([resource])[resource.name],
    )
    result['events'] = W.get_events(resource.name)
    result['lifecycle'] = list(S.rows('10/01', resource.company, resource.department, ('Intake','Retirement'),
                                      (RESOURCE, resource.name))) if S.enabled('10/01') else []
    result['workorders'] = list(S.rows('10/02', resource.company, resource.department, ('WorkOrder',),
                                       (RESOURCE, resource.name))) if S.enabled('10/02') else []
    return result


def activate(args):
    S.require(*DEVICE)
    E.manager()
    prior = S.read('10/01', args['name'], 'Intake')
    resource = device(prior.source_name, lock=True)
    doc = S.read('10/01', prior.name, 'Intake', True)
    S.state(doc, 'Awaiting Activation')
    S.version(doc, args.get('modified'))
    S.native(E.INSPECTION, args['inspection'], ('resource','result','performed_at','content_digest'))
    inspection = E._read(E.INSPECTION, args['inspection'], True)
    if inspection.resource != resource.name or inspection.result != 'Passed' or inspection.content_digest != E.record_digest(inspection):
        frappe.throw('须核对同一设备的完整合格巡检。')
    asset(resource.asset, resource.company)
    if args.get('confirmed') is not True:
        frappe.throw('请确认实际启用及安全验收。')
    resource.enabled = 1
    with S.controlled():
        resource.save()
    return S.public(S.update(doc, 'Active', dict(S.value(doc), inspection=inspection.name), '验收启用'))


def open_tasks(resource, start=None, end=None, lock=False):
    filters = "(equipment=%s or exists(select 1 from `tabRehab Task Equipment` te where te.parent=`tabRehab Treatment Task`.name and te.parenttype='Rehab Treatment Task' and te.equipment=%s)) and status in ('Scheduled','Accepted')"
    values = [resource.name, resource.name]
    if start:
        filters += ' and ends_at>%s'
        values.append(start)
    if end:
        filters += ' and starts_at<%s'
        values.append(end)
    rows = E.rows('Rehab Treatment Task', 'name,starts_at,ends_at,status,modified', filters, values, lock)
    if len(rows) > 200:
        frappe.throw('受影响预约超过 200 条，请缩小处理时窗。')
    return rows


def active_execution(resource):
    active = frappe.db.sql("""select e.name from `tabRehab Treatment Execution` e
        join `tabRehab Treatment Task` t on t.name=e.treatment_task
        where (t.equipment=%s or exists(select 1 from `tabRehab Task Equipment` te where te.parent=t.name and te.parenttype='Rehab Treatment Task' and te.equipment=%s)) and e.status not in ('Ended','Interrupted','Cancelled') limit 1 lock in share mode""", (resource.name,resource.name))
    if active:
        return True
    return bool(frappe.db.sql(f"""select name from `tab{S.RECORD}` where kind='Collection' and status='Collecting'
            and source_name=%s limit 1 lock in share mode""", resource.name))


def retirement(args):
    S.require(*DEVICE)
    resource = device(args['device'], lock=True)
    if active_execution(resource) or open_tasks(resource, lock=True) or not stopped(resource):
        frappe.throw('须先停用设备，并完成未结束执行及预约交接。')
    if frappe.db.exists(S.RECORD, {'kind': 'Retirement', 'source_name': resource.name, 'status': ['in',['Pending Review','Retired']]}):
        frappe.throw('已有原报废申请或报废历史。')
    reviewer = S.reviewer(args.get('reviewer'), '10/01', resource.company, resource.department, 'Rehab Manager')
    body = dict(reason=S.text(args.get('reason'), '报废原因', 2000), evidence=S.text(args.get('evidence'), '报废依据', 2000),
                requested_on=str(now_datetime().date()))
    return S.public(S.create('Retirement', resource.resource_name+' 报废申请', resource.company, resource.department,
                             'Pending Review', body, RESOURCE, resource.name, reviewer))


def review_retirement(args):
    prior = S.read('10/01', args['name'], 'Retirement')
    resource = device(prior.source_name, lock=True)
    doc = S.read('10/01', prior.name, 'Retirement', True)
    S.state(doc, 'Pending Review')
    S.version(doc, args.get('modified'))
    S.reviewed_by(doc, 'Rehab Manager')
    result, note = decision(args)
    if result == 'Approve':
        if active_execution(resource) or open_tasks(resource, lock=True) or not stopped(resource):
            frappe.throw('当前设备仍有未交接业务或可安排资格，不能报废。')
        resource.enabled = 0
        with S.controlled():
            resource.save()
    return S.public(S.update(doc, 'Retired' if result == 'Approve' else 'Returned',
                             dict(S.value(doc), review=note), '报废审批', note))


def decision(args):
    note = S.text(args.get('reason'), '本次处理依据', 2000)
    result = args.get('decision')
    if result not in ('Approve', 'Return') or args.get('confirmed') is not True:
        frappe.throw('请核对本次处理结论并确认。')
    return result, note


def maintenance_window(args, planned):
    if planned:
        start, end = E._window(args.get('starts_at'), args.get('ends_at'))
        if not args.get('starts_at') or not args.get('ends_at') or start < now_datetime():
            frappe.throw('计划停用须明确未来的起止时间。')
    else:
        start = get_datetime(args.get('starts_at')) if args.get('starts_at') else now_datetime()
        end = None
    return start, end


def stopped(resource, lock=True):
    now = now_datetime()
    return not resource.enabled or any(get_datetime(row.starts_at) <= now and
        (not row.until_at or get_datetime(row.until_at) > now)
        for row in E.rows(E.HOLD, 'starts_at,until_at', 'resource=%s and status=%s', (resource.name,'Open'), lock))


def impacts(resource, args, lock=False):
    start, end = maintenance_window(args, args.get('planned') is True)
    values = open_tasks(resource, start, end, lock)
    authorized = [row for row in values if S._visible_link('Rehab Treatment Task', row.name)]
    if len(authorized) != len(values):
        return dict(rows=authorized, complete=False, token=None, started=bool(active_execution(resource)))
    return dict(rows=authorized, complete=True, token=digest([resource.name, S.json_text(values)]),
                started=bool(active_execution(resource)))


def work_order(args):
    resource = device(args['device'], '10/02', True)
    planned = args.get('planned') is True
    S.require(*(DEVICE if planned else (*DEVICE, 'Rehab Therapist', 'Rehab Nurse')))
    reason = S.text(args.get('reason'), '故障现象或停用原因', 2000)
    priority = args.get('priority')
    if priority not in ('Routine', 'Urgent', 'Safety'):
        frappe.throw('请选择本院处置严重度。')
    stop = planned or args.get('stop') is True
    effect = impacts(resource, args, True) if stop else dict(rows=[], complete=True, token=None, started=False)
    if stop and (not effect['complete'] or effect['token'] != args.get('impact_token')):
        frappe.throw('请由授权人员重新核对停用影响及原预约。')
    if args.get('confirmed') is not True:
        frappe.throw('请确认设备身份、停机影响及现场安全处置。')
    hold = None
    if stop:
        start, end = maintenance_window(args, planned)
        result = E.report_hold(resource.name, 'Maintenance' if planned else 'Fault', reason, start, end)
        hold = result['hold']['name']
    owner = S.text(args.get('assignee'), '运维负责人', 140)
    if not S.can(*DEVICE, user=owner):
        S.deny('运维负责人须具备设备管理权限。')
    S.scope('10/02', resource.company, resource.department, owner)
    body = dict(reason=reason, priority=priority, hold=hold, assignee=owner, planned=planned,
                affected=[row.name for row in effect['rows']], active_handover=effect['started'], repairs=[])
    return S.public(S.create('WorkOrder', resource.resource_name+(' 计划停用' if planned else ' 故障报修'),
                             resource.company, resource.department, 'Open', body, RESOURCE, resource.name))


def inspection(args, request_id):
    plan = E._read(E.PLAN, args['plan'])
    resource = device(plan.resource, '10/02', True)
    if args.get('confirmed') is not True:
        frappe.throw('请确认当次设备、检查项目和真实记录时间。')
    result = E.inspect(plan.name, S.json_text(args.get('answers')), args.get('notes') or '',
                       args.get('performed_at'), request_id)
    if result.get('hold'):
        hold = result['hold']['name']
        key = digest(['InspectionWorkOrder', hold])
        existing = frappe.db.get_value(S.RECORD, {'identity_key': key}, 'name')
        work = S.read('10/02', existing) if existing else S.create(
            'WorkOrder', resource.resource_name+' 巡检异常', resource.company, resource.department, 'Open',
            dict(hold=hold, priority='Safety', assignee=plan.assigned_to, inspection=result['inspection']['name'],
                 affected=[], repairs=[], reason='巡检未通过，整改后须原计划合格复检。'), RESOURCE, resource.name, key=key)
        result['work_order'] = work.name
    result.update(device=resource.name, company=resource.company, department=resource.department)
    return result


def original_work(args):
    prior = S.read('10/02', args['name'], 'WorkOrder')
    resource = device(prior.source_name, '10/02', True)
    doc = S.read('10/02', prior.name, 'WorkOrder', True)
    S.version(doc, args.get('modified'))
    return resource, doc, S.value(doc)


def repair(args):
    S.require(*DEVICE)
    resource, doc, body = original_work(args)
    S.state(doc, 'Open', 'Repairing', 'Returned')
    if frappe.session.user != body.get('assignee') and not S.can('Rehab Manager'):
        S.deny('请由当前工单责任人登记维修。')
    completed = args.get('completed') is True
    entry = dict(note=S.text(args.get('reason'), '维修过程与结果', 2000),
                 part=S.text(args.get('part') or '', '更换件', required=False),
                 at=str(now_datetime()), actor=frappe.session.user, completed=completed)
    if completed:
        reference = S.native('Asset Repair', args['repair'], ('asset','repair_status','completion_date'))
        if reference.asset != resource.asset or reference.docstatus != 1 or not reference.completion_date:
            frappe.throw('维修完成须有关联本设备且已提交的原生维修记录。')
        entry['evidence'] = reference.name
        doc.reviewer = S.reviewer(args.get('reviewer'), '10/02', doc.company, doc.department, 'Rehab Manager')
        if doc.reviewer == doc.author:
            S.deny('恢复复核人与原报修人须分开。')
    body['repairs'].append(entry)
    return S.public(S.update(doc, 'Awaiting Verification' if completed else 'Repairing', body, '登记维修', entry['note']))


def verify_repair(args):
    resource, doc, body = original_work(args)
    S.state(doc, 'Awaiting Verification')
    S.reviewed_by(doc, 'Rehab Manager')
    result, note = decision(args)
    if result == 'Return':
        return S.public(S.update(doc, 'Returned', dict(body, verification=note), '恢复验证退回', note))
    if any(args.get(key) is not True for key in ('protection', 'test_session', 'handover')):
        frappe.throw('本体保护、独立测试会话和预约交接均须通过。')
    evidence = S.text(args.get('evidence'), '实际恢复验证依据', 2000)
    repair_ref = S.native('Asset Repair', body['repairs'][-1]['evidence'], ('asset','completion_date'))
    if repair_ref.docstatus != 1 or repair_ref.asset != resource.asset or not repair_ref.completion_date:
        frappe.throw('维修证据已变化，请重新验证。')
    if body.get('hold'):
        hold = E._read(E.HOLD, body['hold'], True)
        token = _release.set(True)
        try:
            E.close_hold(hold.name, str(hold.modified), note, evidence)
        finally:
            _release.reset(token)
    return S.public(S.update(doc, 'Closed', dict(body, verification=note, evidence=evidence,
                                                released_at=str(now_datetime())), '恢复验证通过', note))


def guard_hold_release(hold_name):
    if not _release.get() and frappe.db.table_exists(S.RECORD):
        # A hold linked to a V13 ticket can only be released by its independent
        # verification. Legacy holds retain their original release path.
        keys = frappe.db.sql(f"""select name from `tab{S.RECORD}` where kind='WorkOrder'
            and json_valid(content_json) and json_unquote(json_extract(content_json,'$.hold'))=%s limit 1""", hold_name)
        if keys:
            S.deny('本停机由 V13 运维工单管理，须完成独立恢复验证。')


def reschedule_input(work, args):
    if not S.value(work).get('hold'):
        frappe.throw('所选工单没有原停机范围。')
    source = device(work.source_name, '10/02')
    hold = E._read(E.HOLD, S.value(work)['hold'])
    current = {row.name: row for row in open_tasks(source, hold.starts_at, hold.until_at)}
    entries = args.get('rows')
    if not isinstance(entries, list) or not 1 <= len(entries) <= 30:
        frappe.throw('一次须明确选择 1 至 30 项未开始的受影响预约。')
    output = []
    seen = set()
    for row in entries:
        task = row.get('name')
        if task not in current or task in seen or row.get('equipment') == source.name:
            frappe.throw('只可改派原停机范围内未开始的唯一预约，替代设备须不同。')
        seen.add(task)
        if frappe.db.exists('Rehab Treatment Execution', {'treatment_task':task}):
            frappe.throw('已开始的执行须从原临床交接入口处置。')
        native = S.native('Rehab Treatment Task', task, ('room','therapy_team'))
        output.append(dict(name=task, episode=row.get('episode'), expected_modified=str(current[task].modified),
                           equipment=row.get('equipment'), room=native.room, therapy_team=native.therapy_team,
                           starts_at=row.get('starts_at'), ends_at=row.get('ends_at'), preview_token=row.get('preview_token')))
    return output


def reschedule_preview(args):
    from rehab.treatment_v9_schedule import preview
    work = S.read('10/02', args['name'], 'WorkOrder')
    results = preview('schedule_adjust', {'rows':reschedule_input(work,args)})
    return dict(complete=results['ready']==results['total'], rows=results['rows'])


def reschedule(args):
    from rehab.treatment_v9_schedule import command, planner
    planner()
    work = S.read('10/02', args['name'], 'WorkOrder', True)
    S.version(work,args.get('modified'))
    rows = reschedule_input(work,args)
    result, refs, context = command('schedule_adjust', dict(rows=rows, reason=args.get('reason'),
        risk_acknowledged=args.get('confirmed'), acknowledged=1, targets_confirmed=1,
        notice_text=args.get('notice_text','')), args['request_id'])
    history = S.value(work)
    history.setdefault('schedule_batches', []).append(result['name'])
    S.update(work, work.status, history, '原停机预约逐项改派', result['name'])
    return dict(S.public(work), batch=result['name'], successful=result['successful'], failed=result['failed'])


def protect_resource(doc, old):
    if not old or not doc.enabled or old.enabled or S._writing.get() or not frappe.db.table_exists(S.RECORD):
        return
    if frappe.db.exists(S.RECORD, {'source_type': RESOURCE, 'source_name': doc.name,
                                   'status': ['in',['Awaiting Activation','Retired']]}):
        S.deny('设备须通过原入库验收启用，已报废设备不得再次启用。')
