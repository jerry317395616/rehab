"""Scoped HTTP entry points for V13 department operations and equipment."""
from rehab.function_access import business_whitelist
import csv
from html import escape
from io import StringIO
from urllib.parse import urlencode

import frappe
from frappe.utils import now_datetime, get_datetime
from rehab import operations_v13_store as S
from rehab import operations_v13_equipment as E
from rehab import operations_v13_metrics as M
from rehab import operations_v13_devices as D
from rehab import discipline_api as discipline, live_api
from rehab.permissions import is_manager
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write


@business_whitelist(allow_guest=True, methods=['GET'])
def bootstrap():
    from rehab.billing_v11_api import bootstrap as prior
    result = prior()
    active = frappe.db.table_exists(S.RECORD) and not frappe.conf.get('rehab_v13_frontend_disabled')
    for prefix, key in (('09', 'operations_modules'), ('10', 'equipment_modules')):
        result['capabilities'][key] = [section[-2:] for section in S.SECTIONS if section.startswith(prefix)
                                       and active and S.enabled(section)]
    return result


def arguments(data):
    value = frappe.parse_json(data) or {}
    if not isinstance(value, dict) or len(S.json_text(value)) > 250000:
        frappe.throw('请求字段超出有效范围。')
    return value


def check_section(section, company=None, department=None):
    if section not in S.SECTIONS:
        frappe.throw('工作台入口无效。')
    S.scope(section, company, department)


@business_whitelist()
def options(section):
    check_section(section)
    companies = frappe.get_list('Company', fields=['name'], limit_page_length=2001, order_by='name')
    departments = frappe.get_list('Medical Department', fields=['name'], limit_page_length=2001, order_by='name')
    if len(companies) > 2000 or len(departments) > 2000:
        frappe.throw('机构或科室选项超过在线范围。')
    user = frappe.session.user
    from rehab.project_equipment import TYPE, category_options
    return dict(companies=[r.name for r in companies if S.in_scope(user, 'Company', r.name)],
                departments=[r.name for r in departments if S.in_scope(user, 'Medical Department', r.name)],
                now=str(now_datetime()), user=user,
                equipment_categories=category_options() if section == '10/01' else [],
                create_equipment_category=(section == '10/01' and S.can(*E.DEVICE)
                                           and is_manager() and frappe.has_permission(TYPE, 'create')),
                device_identity_ready=len(frappe.get_hooks('rehab_v13_device_identity_reader') or []) == 1,
                device_packets_ready=len(frappe.get_hooks('rehab_v13_device_batch_verifier') or []) == 1,
                write=S.can(*M.ANALYST, *M.PERFORMANCE, *M.REPORTER, *E.DEVICE, *E.ENGINEER,
                            'Rehab Therapist', 'Rehab Nurse', 'Rehab Discipline Operator'))


@business_whitelist()
def queue(section, company, department='', search='', page=1, device=''):
    check_section(section, company, department)
    page = int(page)
    if not 1 <= page <= 100:
        frappe.throw('页码无效。')
    search = S.text(search, '检索词', required=False).casefold()
    if section == '10/01':
        return E.device_queue(company, department, dict(page=page, search=search))
    if section == '09/04':
        return discipline.get_projects(company, page, search)
    source = (E.RESOURCE, device) if device and section in ('10/02','10/03') else None
    if source:
        source_doc = E.device(device, section)
        if source_doc.company != company or (department and source_doc.department != department):
            S.deny()
    records = list(S.rows(section, company, department, S.SECTIONS[section], source))
    if search:
        records = [row for row in records if any(search in str(row.get(k) or '').casefold()
                                                 for k in ('name', 'title', 'status', 'source_name', 'kind'))]
    return dict(rows=records[(page-1)*20:page*20], total=len(records), page=page, has_more=page*20 < len(records))


@business_whitelist()
def detail(section, name, source='record'):
    check_section(section)
    if source == 'device' and section.startswith('10/'):
        return E.detail(name, section)
    if source == 'inspection' and section == '10/02':
        return E.W.get_inspection(name)
    if source == 'project' and section == '09/04':
        project = discipline.get_project(name)
        project['board'] = discipline.get_board(name)
        project['history'] = discipline.get_history(name)
        project['acceptance'] = [x for x in S.rows('09/04', project['project']['company'], '', ('ServiceAcceptance',))
                                 if x['source_name'] == name]
        return project
    if source == 'work' and section == '09/04':
        work = discipline.get_work(name)
        work['revisions'] = discipline.get_revisions(name)
        return work
    if source == 'revision' and section == '09/04':
        return discipline.get_revision(name)
    if source == 'courses' and section == '09/04':
        return live_api.get_courses(name)
    if source == 'course' and section == '09/04':
        return live_api.get_course(name)
    doc = S.read(section, name)
    if doc.kind == 'ServiceAcceptance':
        discipline.get_project(doc.source_name)
        for ref in S.value(doc)['revisions']:
            discipline.get_revision(ref)
    result = S.public(doc, body=False)
    result['content'] = D.authorized(doc) if section == '10/03' else M.authorized_content(doc)
    result['events'] = S.history(doc)
    return result


@business_whitelist(methods=['POST'])
def preview(section, action, company, department='', data=None):
    check_section(section, company, department)
    args = arguments(data)
    if section == '09/01':
        if action == 'overview':
            return M.overview(company, department, args)
        if action == 'drill':
            return M.drill(company, department, args)
        if action == 'finance':
            return M.charges(company, department, *M.period(args))
        if action == 'efficiency':
            return efficiency(company, department, args)
    if section == '09/02':
        if action == 'workload':
            return M.workload_view(company, department, args)
        if action == 'attendance':
            return M.attendance(company, dict(args, department=department))
    if section.startswith('10/'):
        if action == 'devices':
            # Equipment-list permission is required in addition to the target screen.
            return E.device_queue(company, department, args, section)
        if action == 'impacts':
            resource = E.device(args['device'], '10/02')
            assert_resource_scope(resource, company, department)
            return E.impacts(resource, args)
        if action == 'intake_check' and section == '10/01':
            S.require(*E.DEVICE)
            return E.duplicates(E.intake_data(args))
        if action == 'usage':
            resource = E.device(args['device'], section)
            assert_resource_scope(resource, company, department)
            return E.E.get_usage(resource.name, args['starts_at'], args['ends_at'])
        if action == 'handover':
            work = S.read('10/02', args['name'], 'WorkOrder')
            resource = E.device(work.source_name, '10/02')
            assert_resource_scope(resource, company, department)
            return E.W.get_affected(resource.name, S.value(work)['hold'])
        if action == 'reschedule' and section == '10/02':
            return E.reschedule_preview(args)
    frappe.throw('此入口不支持所选核对动作。')


def assert_resource_scope(resource, company, department):
    if resource.company != company or (department and resource.department != department):
        S.deny('原设备不在当前工作台范围。')


def efficiency(company, department, args):
    from rehab.operations_v13_capacity import device_efficiency
    return device_efficiency(company,department,*M.period(args,62))


def register_acceptance(company, department, args):
    S.require('Rehab Manager','Rehab Discipline Operator')
    project = discipline.get_project(args['project'])
    if project['project']['company'] != company or project['project']['status'] != 'Active':
        frappe.throw('请选择本机构正在履约的原学科项目。')
    if not project['can_manage']:
        S.deny()
    references = args.get('revisions')
    if not isinstance(references, list) or not 1 <= len(references) <= 30 or len(set(references)) != len(references):
        frappe.throw('须逐项选择实际完成的已审核成果。')
    confirmed = []
    for name in references:
        revision = discipline.get_revision(name)
        work = discipline.get_work(revision['revision']['work'])['work']
        if (work['project'] != args['project'] or revision['revision']['status'] != 'Approved' or
                not revision['source_current'] or not revision['content']['performed_on']):
            frappe.throw('须选用本项目有实际完成日期的已审核成果，原依据仍须有效。')
        confirmed.append(dict(work=work['name'], title=work['title'], kind=work['kind'],
                              revision=name, performed_on=revision['content']['performed_on']))
    reviewer = S.reviewer(args.get('reviewer'), '09/04', company, department, 'Rehab Manager', 'Rehab Discipline Operator')
    reason = S.text(args.get('reason'), '实际交付及合同范围说明', 2000)
    return S.public(S.create('ServiceAcceptance', project['project']['title']+' 验收', company, department, 'Pending Review',
                             dict(revisions=references, deliverables=confirmed, reason=reason), 'Rehab Discipline Project',
                             args['project'], reviewer))


def review_acceptance(args):
    doc = S.read('09/04', args['name'], 'ServiceAcceptance', True)
    S.state(doc, 'Pending Review')
    S.version(doc, args.get('modified'))
    S.reviewed_by(doc, 'Rehab Manager','Rehab Discipline Operator')
    project = discipline.get_project(doc.source_name)
    if not project['can_manage']:
        S.deny('验收人须具有本项目的统筹权限。')
    body = S.value(doc)
    decision, note = E.decision(args)
    for ref in body['revisions']:
        revision = discipline.get_revision(ref)
        if revision['revision']['status'] != 'Approved' or not revision['source_current']:
            frappe.throw('已审核成果依据发生变化。')
    body['conclusion'] = note
    if decision == 'Return':
        followup = dict(title='验收补交任务', kind='Survey', assigned_to=args['assignee'],
                        due_on=args['due_on'], brief=note, native_task='')
        work = discipline.create_work(doc.source_name, followup, args['request_id'])
        body['followup'] = work['work']['name']
    return S.public(S.update(doc, 'Accepted' if decision == 'Approve' else 'Returned', body, '保存验收结论', note))


def new_plan(args):
    resource = E.device(args['device'], '10/02')
    result = E.E.create_plan(resource.name, args['title'], args['first_due'], args['interval_days'],
                             args['assignee'], S.json_text(args['checklist']), args['reference'])
    return dict(device=resource.name, company=resource.company, department=resource.department, plan=result)


def request_output(args):
    S.require(*M.REPORTER, *M.PERFORMANCE)
    source = args.get('source_section') or '09/03'
    if source not in ('09/02', '09/03'):
        frappe.throw('输出来源无效。')
    doc = S.read(source, args['name'], 'Report' if source == '09/03' else 'PeriodClose')
    S.state(doc, 'Complete', 'Sealed')
    S.version(doc, args.get('modified'))
    purpose = S.text(args.get('reason'), '导出或打印用途', 2000)
    mode = args.get('mode')
    if mode not in ('csv','pdf','print') or args.get('confirmed') is not True:
        frappe.throw('请核对输出格式、范围和用途后确认。')
    body = M.authorized_content(doc)
    permission = 'Rehab Report Printer' if mode == 'print' else 'Rehab Report Exporter'
    if not S.can(permission):
        S.deny('当前岗位缺少原始执行的报表输出权限。')
    include_detail = args.get('include_detail') is True
    if include_detail:
        authorize_output_details(body)
    out = S.create('Output', doc.title+' 输出', doc.company, doc.department, 'Ready',
                   dict(report=doc.name, source_section=source, source_digest=doc.content_digest, mode=mode, reason=purpose,
                        column_set='summary_and_detail' if include_detail else 'summary'), S.RECORD, doc.name)
    return dict(S.public(out, body=False), url='/api/method/rehab.operations_v13_api.download?'+urlencode({'name':out.name}))


@business_whitelist()
def download(name):
    identity = frappe.get_doc(S.RECORD, S.text(name,'输出编号',140))
    if identity.kind != 'Output' or identity.author != frappe.session.user:
        S.deny('当前账号没有原输出权限。')
    out = S.read(S.value(identity)['source_section'], name, 'Output')
    if frappe.session.user != out.author or get_datetime(out.creation) + M.timedelta(hours=24) <= now_datetime():
        S.deny('输出须由原申请人在 24 小时内使用。')
    data = S.value(out)
    source = S.read(data['source_section'], data['report'])
    permission = 'Rehab Report Printer' if data['mode'] == 'print' else 'Rehab Report Exporter'
    if not S.can(permission):
        S.deny('当前岗位缺少原始执行的报表输出权限。')
    if data['source_digest'] != source.content_digest:
        frappe.throw('报表版本摘要已变化，须重新申请。')
    content = M.authorized_content(source)
    show_detail = data['column_set']=='summary_and_detail'
    if show_detail:
        authorize_output_details(content)
    selected = content.get('parameters',{}).get('columns') or M.REPORT_COLUMNS
    cells = [[item['metric'], item['unit'], str(content.get('metrics', {}).get(key, '—'))]
             for item, key in zip(M.DEFINITIONS, M.REPORT_COLUMNS) if key in selected]
    finance = content.get('finance') or {}
    for item in finance.get('totals', []):
        cells.append(['已入账净额', item['currency'], item['net']])
    columns = ['指标', '单位', '结果']
    details = []
    if show_detail:
        details = [['原执行','患者编号','就诊','疗程','项目','实际执行人','完成时间']]
        details += [[str(row.get(k) or '') for k in ('name','patient','encounter','episode','project','actor','end')]
                    for row in content['rows']]
    if data['mode'] == 'csv':
        stream = StringIO()
        safe_details = [["'"+cell if cell.lstrip().startswith(('=','+','-','@')) else cell for cell in row]
                        for row in details]
        csv.writer(stream).writerows([columns,*cells,*([[]]+safe_details if safe_details else [])])
        mime, filecontent, ext = 'text/csv', ('\ufeff'+stream.getvalue()).encode('utf-8'), 'csv'
    else:
        from frappe.utils.pdf import get_pdf
        rows = ''.join('<tr>'+''.join('<td>'+escape(cell)+'</td>' for cell in row)+'</tr>' for row in [columns,*cells,*details])
        html = f'<meta charset="utf-8"><h1>{escape(source.title)}</h1><p>{escape(source.name)}</p><table>{rows}</table>'
        mime, filecontent, ext = ('text/html',html.encode('utf-8'),'html') if data['mode']=='print' else ('application/pdf',get_pdf(html),'pdf')
    S.event(out, '打印输出' if data['mode']=='print' else '下载报表', data['reason'])
    frappe.db.commit()
    frappe.local.response.update(type='download', filename=f'v13-{source.name}.{ext}', content_type=mime,
                                 filecontent=filecontent, display_content_as='inline' if ext=='html' else 'attachment')


def authorize_output_details(content):
    if not S.can('Rehab Report Detail Exporter'):
        S.deny('输出患者明细须具有独立的明细导出权限。')
    for patient in {row['patient'] for row in content.get('rows',[])}:
        person = S.native('Patient',patient,('name',))
        if not frappe.has_permission('Patient','export',doc=person):
            S.deny('现有患者明细导出权限不覆盖此快照。')


COMMANDS = {
    '09/01': {
        'freeze': lambda c,d,a: M.freeze(c,d,a), 'metric_policy': lambda c,d,a: M.policy(c,d,a,'MetricPolicy'),
        'screen': lambda c,d,a: M.policy(c,d,a,'Screen'),
        'review_metric': lambda c,d,a: M.review('09/01',a,M.ANALYST,'Published'),
    },
    '09/02': {
        'allocation': M.allocation, 'review_allocation': lambda c,d,a: M.review_allocation(a), 'seal': M.seal_period,
        'output': lambda c,d,a: request_output(dict(a, source_section='09/02')),
        'attendance_issue': M.attendance_issue, 'review_attendance': lambda c,d,a: M.review_attendance(a),
    },
    '09/03': {
        'report': M.report, 'cancel': lambda c,d,a: M.cancel_report(a), 'output': lambda c,d,a: request_output(a),
    },
    '09/04': {
        'acceptance': register_acceptance, 'review_acceptance': lambda c,d,a: review_acceptance(a),
        'project': lambda c,d,a: discipline.create_project(dict(a['content'], company=c), a['request_id']),
        'edit_project': lambda c,d,a: discipline.edit_project(a['name'],a['modified'],dict(a['content'],company=c)),
        'activate_project': lambda c,d,a: discipline.change_project(a['name'],a['modified'],'activate',a.get('reason','')),
        'work': lambda c,d,a: discipline.create_work(a['name'],a['content'],a['request_id']),
        'revision': lambda c,d,a: discipline.create_revision(a['name'],a['content'],a['request_id']),
        'review_revision': lambda c,d,a: discipline.review_revision(a['name'],a['modified'],a['decision'],a.get('reviewer',''),a.get('reason','')),
        'course': lambda c,d,a: live_api.create_course(a['content'],a['request_id']),
        'course_transition': lambda c,d,a: live_api.change_course(a['name'],a['modified'],a['decision'],a['reason'],a.get('reviewer')),
        'grant_viewer': lambda c,d,a: live_api.add_viewer(a['name'],a['user'],a['valid_until'],a['reason'],a['request_id']),
    },
    '10/01': {
        'intake': E.intake, 'activate': lambda c,d,a: E.activate(a),
        'retire': lambda c,d,a: E.retirement(a), 'review_retirement': lambda c,d,a: E.review_retirement(a),
        'equipment_category': lambda c,d,a: E.update_category(a),
        'create_equipment_category': lambda c,d,a: E.create_category(a),
    },
    '10/02': {
        'work_order': lambda c,d,a: E.work_order(a), 'plan': lambda c,d,a: new_plan(a),
        'inspection': lambda c,d,a: E.inspection(a,a['request_id']), 'repair': lambda c,d,a: E.repair(a),
        'verify_repair': lambda c,d,a: E.verify_repair(a),
        'reschedule': lambda c,d,a: E.reschedule(a),
    },
    '10/03': {
        'protocol': lambda c,d,a: D.draft(a), 'verify': lambda c,d,a: D.verify(a), 'submit_protocol': lambda c,d,a: D.submit(a),
        'publish': lambda c,d,a: D.publish(a), 'bind': lambda c,d,a: D.bind(a), 'end': lambda c,d,a: D.end(a),
        'link': lambda c,d,a: D.link_report(a), 'isolate': lambda c,d,a: D.isolate(a),
        'control': lambda c,d,a: D.control_request(a), 'review_control': lambda c,d,a: D.control_review(a),
        'replay_offline': lambda c,d,a: D.replay_offline(a), 'review_isolation': lambda c,d,a: D.review_isolation(a),
    },
}


@business_whitelist(methods=['POST'])
@controlled_write
@atomic
def command(section, action, request_id, company, department='', data=None):
    check_section(section, company, department)
    handler = COMMANDS[section].get(action)
    if not handler:
        frappe.throw('操作不属于当前工作台。')
    args = dict(arguments(data), request_id=request_id)
    if args.get('device'):
        assert_resource_scope(E.device(args['device'], section), company, department)
    if args.get('name') and section != '09/04':
        original = S.read(section, args['name'])
        if original.company != company or (department and original.department != department):
            S.deny('原记录不在当前工作台范围。')
    if action in ('intake','allocation','seal','attendance_issue') and not department:
        frappe.throw('请明确选择办理科室。')

    def authorize(result):
        if result.get('kind') == 'Output':
            doc = S.read(section, result['name'], 'Output')
        elif result.get('kind') and result.get('name'):
            doc = S.read(section, result['name'])
        else:
            if result.get('device'):
                assert_resource_scope(E.device(result['device'], section), company, department)
            if section == '09/04' and result.get('project'):
                discipline.get_project(result['project']['name'])
            if section == '09/04' and result.get('work'):
                discipline.get_work(result['work']['name'])
            if section == '09/04' and result.get('revision'):
                discipline.get_revision(result['revision']['name'])
            if section == '09/04' and result.get('course'):
                live_api.get_course(result['course']['name'])
            return
        if section == '10/03':
            D.authorized(doc)
        else:
            M.authorized_content(doc)

    def execute():
        try:
            return handler(company, department, args)
        except KeyError as error:
            frappe.throw(f'缺少原业务办理字段 {error.args[0]}。')

    return S.run_once(action, request_id, [section, company, department, args], execute, authorize)
