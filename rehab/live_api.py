"""Reviewed live publication, scoped operators and retained viewer grants."""
from rehab.function_access import business_whitelist
from datetime import timedelta, date
import frappe
from frappe.utils import now_datetime, get_datetime, today, get_system_timezone
from rehab.live_rules import COURSE, GRANT, SEGMENT, EVENT, content, canonical, digest, operation, page
from rehab.live_sources import read, parsed, editor, reviewer
from rehab.discipline_sources import read_project, read_work, team_role, can_manage, deny
from rehab.assistant_sources import access_fields
from rehab.knowledge_permissions import staff
from rehab.protocol_api import checked, actor_lock, request_key, version
from rehab.screening_api import atomic
from rehab.patient_portal_rules import text


def save(doc, action):
    with operation(action):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def event(course, action, reason=''):
    save(frappe.get_doc(dict(doctype=EVENT, course=course.name, company=course.company,
        actor=frappe.session.user, event_time=now_datetime(), action=action, reason=reason,
        content_digest=course.content_digest)), 'event')


def request(action, request_id, payload, dt):
    key = request_key('live-' + action, request_id)
    signature = digest(payload)
    old = frappe.db.get_value(dt, {'request_key': key}, ['name', 'request_digest'], as_dict=True)
    if old and old.request_digest != signature:
        frappe.throw('同一请求不能更换直播内容。')
    return key, signature, old.name if old else None


def assign(doc, value):
    doc.update({k: value[k] for k in ('project', 'work', 'title', 'starts_at', 'ends_at', 'audience', 'review_due_on')})
    doc.content_json = canonical(value)
    doc.content_digest = digest(value)


def change_token(course):
    # Ingest counters change every few seconds, but do not invalidate an operator's
    # confirmation of the same frozen content and publication/review state.
    return digest([str(course.get(k) or '') for k in ('status','content_digest','last_edited_by',
        'reviewer','reviewed_by','reviewed_at','replay_reviewed_by','replay_reviewed_at')])


def dto(course, project):
    can_operate=editor(course,project)
    independent=frappe.session.user not in (course.created_by,course.last_edited_by)
    active=project.status=='Active'
    return dict(course={k: course.get(k) for k in (
        'name', 'company', 'project', 'work', 'title', 'status', 'modified', 'created_by',
        'last_edited_by', 'reviewer', 'reviewed_by', 'reviewed_at', 'review_note',
        'started_by', 'started_at', 'ended_by', 'ended_at', 'state_reason', 'segment_count',
        'total_bytes', 'total_duration', 'last_segment_at', 'replay_reviewed_by', 'replay_reviewed_at', 'replay_note')},
        content=parsed(course), can_edit=editor(course, project) and course.status == 'Draft',
        can_operate=can_operate, can_manage=can_manage(project),
        can_review=reviewer(project) and frappe.session.user == course.reviewer and
            frappe.session.user not in (course.created_by, course.last_edited_by),
        can_submit=can_operate and active and course.status=='Draft',
        can_start=can_operate and active and course.status=='Approved',
        can_finish=can_operate and course.status=='Live' and bool(course.segment_count),
        can_publish_replay=course.status=='Ended' and bool(course.segment_count) and not course.replay_reviewed_at and
            independent and frappe.session.user!=course.started_by and reviewer(project),
        can_stop=(can_manage(project) or frappe.session.user==course.reviewer) and course.status not in ('Cancelled','Withdrawn'),
        change_token=change_token(course),contract_service_accepted=False)


@business_whitelist()
def get_options():
    if not staff():
        deny()
    return dict(timezone=get_system_timezone(), server_time=str(now_datetime()), self=frappe.session.user)


@business_whitelist()
def get_context(project_name):
    project=read_project(project_name)
    access_fields(COURSE)
    from rehab.discipline_sources import parsed as project_content
    members=project_content(project)['team']
    works=[]
    names=frappe.get_all('Rehab Discipline Work',filters={'project':project.name,'kind':'LiveService','status':'Open'},pluck='name',limit_page_length=501)
    if len(names)>500:frappe.throw('关联直播任务超过完整在线范围。')
    for name in names:
        try:work,parent=read_work(name)
        except frappe.PermissionError:continue
        works.append(dict(value=work.name,label=work.title))
    return dict(project={k:project.get(k) for k in ('name','title','company','status','starts_on','ends_on')},
        reviewers=[m['user'] for m in members if reviewer(project,m['user'])],works=works,
        can_create=project.status=='Active' and (can_manage(project) or team_role(project)=='Editor'))


@business_whitelist()
def get_courses(project_name, page_number=1):
    project = read_project(project_name)
    access_fields(COURSE)
    number = checked(page, page_number)
    names = frappe.get_all(COURSE, filters={'project': project.name}, pluck='name',
        order_by='starts_at desc,name desc', limit_page_length=501)
    if len(names) > 500:
        frappe.throw('项目课程超过完整在线范围。')
    rows = []
    for name in names:
        try:
            course, parent = read(name)
        except frappe.PermissionError:
            continue
        rows.append({k: course.get(k) for k in ('name', 'title', 'status', 'audience', 'starts_at', 'ends_at', 'segment_count')})
    return dict(rows=rows[(number-1)*20:number*20], page=number, has_more=len(rows)>number*20,
        can_create=can_manage(project) or team_role(project)=='Editor')


@business_whitelist()
def get_course(name):
    return dto(*read(name))


@business_whitelist(methods=['POST'])
@atomic
def create_course(value, request_id):
    actor_lock()
    value = checked(content, value)
    project = read_project(value['project'], True)
    access_fields(COURSE)
    if not (can_manage(project) or team_role(project) == 'Editor') or project.status != 'Active':
        deny()
    if not str(project.starts_on) <= value['starts_at'][:10] <= value['ends_at'][:10] <= str(project.ends_on):
        frappe.throw('课程时间须处于所属运营项目期间。')
    if value['work']:
        work, parent = read_work(value['work'])
        if parent.name != project.name or work.kind != 'LiveService' or work.status != 'Open':
            frappe.throw('请选择本项目在办的直播服务任务。')
    key, signature, old = request('create', request_id, value, COURSE)
    if old:
        return dto(*read(old))
    if frappe.db.count(COURSE, {'project': project.name}) >= 500:
        frappe.throw('每个项目最多保留500场课程。')
    doc = frappe.get_doc(dict(doctype=COURSE, company=project.company, created_by=frappe.session.user,
        last_edited_by=frappe.session.user, status='Draft', request_key=key, request_digest=signature))
    assign(doc, value)
    save(doc, 'create')
    event(doc, 'Created')
    return dto(doc, project)


@business_whitelist(methods=['POST'])
@atomic
def edit_course(name, expected_modified, value):
    actor_lock()
    course, project = read(name, True)
    version(course, expected_modified)
    if not editor(course, project) or course.status != 'Draft' or project.status != 'Active':
        deny()
    value = checked(content, value)
    if (value['project'], value['work']) != (course.project, course.work or ''):
        frappe.throw('课程不能更换运营项目或来源任务。')
    if not str(project.starts_on) <= value['starts_at'][:10] <= value['ends_at'][:10] <= str(project.ends_on):
        frappe.throw('课程时间须处于运营项目期间。')
    assign(course, value)
    course.last_edited_by = frappe.session.user
    save(course, 'edit')
    event(course, 'Edited')
    return dto(course, project)


@business_whitelist(methods=['POST'])
@atomic
def change_course(name, expected_modified, action, reason, assigned_reviewer=None, expected_state_token=None):
    actor_lock()
    course, project = read(name, True)
    if expected_state_token is not None:
        import hmac
        expected_state_token=checked(text,expected_state_token,'课程办理版本',140)
        if not hmac.compare_digest(expected_state_token,change_token(course)):
            frappe.throw('课程介绍或发布审核状态已变化，请刷新后重新办理。')
    else:
        version(course, expected_modified)
    reason = checked(text, reason, '办理说明', 3000)
    actor = frappe.session.user
    if action == 'submit':
        if course.status != 'Draft' or not editor(course, project) or project.status != 'Active':
            deny()
        assigned_reviewer = checked(text, assigned_reviewer, '指定审核人')
        if assigned_reviewer in (course.created_by, course.last_edited_by) or not reviewer(project, assigned_reviewer):
            deny('须选择另一名当前团队审核或统筹人员。')
        course.status = 'In Review'
        course.reviewer = assigned_reviewer
        save(course, 'review')
    elif action in ('approve', 'return'):
        if course.status != 'In Review' or actor != course.reviewer or actor in (course.created_by, course.last_edited_by) or not reviewer(project):
            deny()
        if project.status != 'Active' or str(course.review_due_on) < today():
            frappe.throw('运营项目或课程复核期限无效。')
        # A returned frozen submission is retained. Corrections use a new course.
        course.status = 'Approved' if action == 'approve' else 'Returned'
        course.reviewed_by, course.reviewed_at, course.review_note = actor, now_datetime(), reason
        save(course, 'review')
    elif action == 'start':
        if course.status != 'Approved' or not editor(course, project) or project.status != 'Active':
            deny()
        now = now_datetime()
        if not get_datetime(course.starts_at)-timedelta(minutes=30) <= now <= get_datetime(course.ends_at)+timedelta(minutes=30):
            frappe.throw('只能在计划开课前30分钟至结束后30分钟内开启直播。')
        if str(course.review_due_on) < today():
            frappe.throw('课程已超过复核截止日期。')
        course.status, course.started_by, course.started_at = 'Live', actor, now
        course.state_reason = reason
        save(course, 'state')
    elif action == 'finish':
        if course.status != 'Live' or not editor(course, project) or not course.segment_count:
            deny('只有已接收到实际分片的直播才能结束为已直播课程。')
        course.status, course.ended_by, course.ended_at = 'Ended', actor, now_datetime()
        course.state_reason = reason
        save(course, 'state')
    elif action == 'publish_replay':
        if course.status != 'Ended' or not course.segment_count or course.replay_reviewed_at or actor in (course.created_by, course.last_edited_by, course.started_by) or not reviewer(project):
            deny('回放须由未编写介绍、未开启直播的另一名审核人员确认。')
        if str(course.review_due_on) < today():
            frappe.throw('课程已超过复核截止日期。')
        from rehab.live_ingest import verify_recording
        verify_recording(course)
        course.replay_reviewed_by, course.replay_reviewed_at, course.replay_note = actor, now_datetime(), reason
        save(course, 'review')
    elif action in ('withdraw', 'cancel'):
        if not can_manage(project) and actor != course.reviewer:
            deny()
        if action == 'cancel' and course.status not in ('Draft', 'In Review', 'Returned', 'Approved'):
            frappe.throw('直播开始后须使用撤回。')
        if course.status in ('Withdrawn', 'Cancelled'):
            frappe.throw('课程已经停止发布。')
        course.status = 'Withdrawn' if action == 'withdraw' else 'Cancelled'
        course.state_reason = reason
        save(course, 'state')
    else:
        frappe.throw('直播办理动作无效。')
    event(course, action, reason)
    return dto(course, project)


@business_whitelist(methods=['POST'])
@atomic
def add_viewer(name, user, valid_until, reason, request_id):
    actor_lock()
    course, project = read(name, True)
    access_fields(GRANT)
    if not can_manage(project) or course.audience != 'Whitelist' or course.status in ('Cancelled', 'Withdrawn'):
        deny()
    user = checked(text, user, '学员账号')
    if user == 'Guest' or not frappe.db.get_value('User', user, 'enabled'):
        frappe.throw('须填写已启用的实际学员账号。')
    try:
        end = date.fromisoformat(valid_until)
    except (TypeError, ValueError):
        frappe.throw('白名单有效日期无效。')
    if end.isoformat() != valid_until or not today() <= valid_until <= str(course.review_due_on):
        frappe.throw('白名单有效日期须介于今天与课程复核截止日期之间。')
    reason = checked(text, reason, '授权依据', 3000)
    payload = [course.name, user, valid_until, reason]
    key, signature, old = request('viewer', request_id, payload, GRANT)
    if old:
        grant = frappe.get_doc(GRANT, old)
        return dict(name=grant.name, status=grant.status)
    if frappe.db.exists(GRANT, {'course': name, 'user': user, 'status': 'Active'}):
        frappe.throw('该学员已有未撤回的授权，请先撤回原授权。')
    if frappe.db.count(GRANT, {'course': name}) >= 10000:
        frappe.throw('每场课程最多保留10000次白名单授权记录。')
    grant = save(frappe.get_doc(dict(doctype=GRANT, company=course.company, course=course.name, user=user,
        valid_until=valid_until, status='Active', granted_by=frappe.session.user, reason=reason,
        request_key=key, request_digest=signature)), 'grant')
    event(course, 'ViewerGranted', reason)
    return dict(name=grant.name, status=grant.status)


@business_whitelist(methods=['POST'])
@atomic
def revoke_viewer(name, grant_name, reason):
    actor_lock()
    course, project = read(name, True)
    access_fields(GRANT)
    if not can_manage(project):
        deny()
    grant = frappe.get_doc(GRANT, checked(text, grant_name, '授权编号'), for_update=True)
    if grant.course != course.name or grant.company != course.company or grant.status != 'Active':
        deny()
    grant.status, grant.revoked_by, grant.revoked_at = 'Revoked', frappe.session.user, now_datetime()
    grant.revoke_reason = checked(text, reason, '撤回依据', 3000)
    save(grant, 'grant')
    event(course, 'ViewerRevoked', grant.revoke_reason)
    return dict(name=grant.name, status=grant.status)


@business_whitelist()
def get_history(name, page_number=1, kind='Events'):
    course, project = read(name)
    number = checked(page, page_number)
    if kind == 'Viewers':
        if not can_manage(project):
            deny()
        dt, fields = GRANT, ['name', 'user', 'status', 'valid_until', 'granted_by', 'reason', 'revoked_by', 'revoked_at', 'revoke_reason']
    elif kind == 'Events':
        dt, fields = EVENT, ['name', 'actor', 'event_time', 'action', 'reason']
    else:
        frappe.throw('历史类型无效。')
    access_fields(dt)
    rows = frappe.get_all(dt, filters={'course': course.name}, fields=fields,
        order_by='creation desc,name desc', limit_start=(number-1)*30, limit_page_length=31)
    return dict(rows=rows[:30], page=number, has_more=len(rows)>30)
