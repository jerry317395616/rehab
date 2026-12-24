"""Order-level responsibility routing, independent of actual appointments."""
from datetime import timedelta
import frappe
from frappe.utils import get_datetime, getdate, now_datetime
from rehab import charge_access as A, assignment_api as R, team_dispatch as Q
from rehab import dispatch_permissions as P, staff_project_scope as S
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.medical_staff import department_lead_scope, lead_choices
from rehab.scheduling_writes import atomic_task_action, controlled_write
from rehab import treatment_execution_role as execution
from rehab.dispatch_availability import estimates, priority

ORDER_FIELDS = ("patient", "patient_name", "company", "clinical_department", "care_setting", "therapy_type", "sessions_planned", "start_date", "end_date", "frequency", "clinical_notes", "status", "patient_encounter", "inpatient_record")
ITEM_FIELDS = ("rehab_order", "company", "department", "patient", "origin_team", "status", "returned_to", "returned_at", "assigned_to", "assigned_team", "assignment_rule", "action_by", "reason")
ACTIONS = {"assign": "分派", "adjust": "调整分派", "clear": "解除分派", "enqueue": "交治疗组分派", "withdraw": "撤回待办"}


def access():
    from rehab.console_menu import DISPATCH, require_workstation

    require_workstation(DISPATCH)
    for dt, fields in ((P.ITEM, ITEM_FIELDS), (P.RULE, R.FIELDS[1:]), (P.ORDER, ORDER_FIELDS), (Q.TEAM,("team_name","company","department","enabled","team_lead","members"))):
        A.require(dt, "read")
        required = set(fields) - {"revision", "content_digest"} if dt == P.RULE else set(fields)
        if not required.issubset(A.fields(dt, required)):
            A.fail("缺少治疗分派或医嘅读取字段权限。", frappe.PermissionError)
    child=("therapist","valid_from","valid_to","mentor","member_role")
    if not set(child).issubset(A.fields("Rehab Therapy Team Member",child,parent=Q.TEAM)):
        A.fail("缺少治疗组成员字段读取权限。",frappe.PermissionError)


def order(name, lock=False, *, scope=...):
    access(); doc = A.checked(P.ORDER, name, lock=lock)
    if scope is ...:
        scope = department_lead_scope()
    if scope is not None and scope != (doc.company, doc.clinical_department):
        A.fail("当前医嘱不在本人的机构和科室分派范围内。", frappe.PermissionError)
    for dt, field in (("Patient", "patient"), ("Company", "company"), ("Medical Department", "clinical_department"), ("Therapy Type", "therapy_type")):
        A.checked(dt, doc.get(field))
    return doc


def routing(doc, lock=False):
    context = R.context(doc, lock)
    pending = frappe.db.sql("select name from `tabRehab Team Dispatch Item` where open_order=%s order by name limit 2 for update",doc.name,as_dict=True) if lock else frappe.get_all(P.ITEM, filters={"open_order": doc.name}, fields=["name"], limit_page_length=2)
    if len(pending) > 1:
        A.fail("存在重复待分派记录，请核对历史。")
    item = A.checked(P.ITEM, pending[0].name) if pending else None
    return context, item


def counts(doc, lock=False):
    from rehab.schedule_view_rules import treatment_progress
    tasks = frappe.db.sql("select name,status,therapy_session from `tabRehab Treatment Task` where rehab_order=%s and status in ('Scheduled','Accepted','Completed') order by name limit 20001 for update",doc.name,as_dict=True) if lock else frappe.get_all("Rehab Treatment Task", filters={"rehab_order": doc.name, "status": ["in", ["Scheduled", "Accepted", "Completed"]]}, fields=["name", "status", "therapy_session"], limit_page_length=20001)
    sessions = frappe.db.sql("select name,docstatus,rehab_treatment_task from `tabTherapy Session` where rehab_order=%s and docstatus!=2 order by name limit 20001 for update",doc.name,as_dict=True) if lock else frappe.get_all("Therapy Session", filters={"rehab_order": doc.name, "docstatus": ["!=", 2]}, fields=["name", "docstatus", "rehab_treatment_task"], limit_page_length=20001)
    if max(len(tasks), len(sessions)) > 20000:
        A.fail("医嘱治疗记录过多，请缩小业务范围核对。")
    try:
        return treatment_progress(tasks, sessions, doc.sessions_planned)
    except ValueError as error:
        A.fail(str(error))


def source_error(doc, lock=False):
    if doc.status not in ("Pending Review", "Awaiting Signature", "Authorized"):
        return "医嘱尚未提交或已关闭，只保留历史查看。"
    if doc.status == "Authorized":
        from rehab.state import authorization_error
        error = authorization_error(doc)
        if error:
            return error
    if doc.end_date and getdate(doc.end_date) < getdate():
        return "医嘱已超过有效期。"
    from rehab.discharge_status import assert_schedulable
    messages = list(frappe.local.message_log or [])
    try:
        assert_schedulable(doc, lock)
        project = A.checked("Therapy Type", doc.therapy_type)
        if project.get("rehab_catalog_disabled") or project.get("disabled"):
            return "治疗项目已停用。"
    except (frappe.ValidationError, frappe.PermissionError) as error:
        return str(error)
    finally:
        frappe.local.message_log = messages
    return ""


def check_team(doc, team):
    if not team.enabled or (team.company, team.department) != (doc.company, doc.clinical_department):
        A.fail("请选择同机构、同科室的启用治疗组。")


def person_labels(doc, people, scope):
    if scope == (doc.company, doc.clinical_department):
        # These references come from checked orders or the selected team's members.
        names = sorted(set(people) - {None, ""})
        return {row.name: row.full_name or "未登记姓名" for row in frappe.get_all(
            "User", filters={"name": ["in", names]}, fields=["name", "full_name"],
        )} if names else {}
    from rehab.team_console import labels
    return labels(people)


def target(doc, person, team, effective, lock=False, scope=None):
    from rehab.team_mentoring import active_member, booking_mentor

    check_team(doc, team)
    if scope is None:
        A.checked("User", person)
    elif scope != (doc.company, doc.clinical_department):
        A.fail("仅可分派本人所属机构和医疗科室的医嘱。", frappe.PermissionError)
    if not active_member(team, person, effective.date(), effective.date()):
        A.fail("治疗师账号或组内有效成员关系不符合要求。")
    if lock:
        S.lock_account(person)
    if not S.can_use_account(person, doc.company):
        A.fail("治疗师账号或组内有效成员关系不符合要求。")
    execution.require(doc, person)
    for dt, name in (("Patient",doc.patient),("Medical Department",doc.clinical_department),("Therapy Type",doc.therapy_type)):
        if not _visible_link(dt, name, person):
            A.fail("治疗师缺少患者、科室或项目的当前访问权限。")
    from rehab.admin_qualification import assert_current
    assert_current(person, doc.company, doc.clinical_department, doc.therapy_type, effective, effective+timedelta(minutes=1), lock)
    if booking_mentor(team, person, doc.therapy_type, effective.date(), effective.date(), lock)[1]:
        A.fail("实习治疗师缺少有效的组内带教关系或带教项目资格。")


def invalid_assignment(doc, rule):
    if not rule:
        return ""
    # Internal safety check does not disclose hidden staff or team identifiers.
    team = frappe.get_doc(Q.TEAM, rule.therapy_team) if rule.therapy_team and frappe.db.exists(Q.TEAM, rule.therapy_team) else None
    from rehab.team_mentoring import active_member
    at = max(now_datetime(), get_datetime(rule.effective_from))
    if not team or not team.enabled or (team.company,team.department)!=(doc.company,doc.clinical_department):
        return "原治疗组已停用或不再适用，请重新办理分派。"
    if not active_member(team, rule.assigned_to, at.date(), at.date()) or not S.can_use_account(rule.assigned_to, doc.company) or not S.allowed(rule.assigned_to, doc.company, doc.therapy_type):
        return "原责任人员、成员有效期或项目范围已变化，请重新办理分派。"
    if not execution.matches(rule.assigned_to, execution.from_order(doc)):
        return "原责任人员的执行岗位授权已变化，请重新办理分派。"
    messages = list(frappe.local.message_log or [])
    try:
        from rehab.admin_qualification import assert_current
        assert_current(rule.assigned_to, doc.company, doc.clinical_department, doc.therapy_type, at, at+timedelta(minutes=1))
    except (frappe.PermissionError, frappe.ValidationError):
        return "原责任人员的已登记资质已变化，请重新核实分派。"
    finally:
        frappe.local.message_log = messages
    return ""


def managed(doc, item, context, scope=None):
    if scope is not None and scope != (doc.company, doc.clinical_department):
        return False
    if not P.native("write") or not P.native("create", P.RULE):
        return False
    if P.native("create"):
        return True
    rule = context["history"][-1] if context["history"] and context["history"][-1].action == "Set" else None
    name = item.origin_team if item else rule.therapy_team if rule else None
    if not name or not _visible_link(Q.TEAM, name):
        return False
    team = frappe.get_doc(Q.TEAM, name)
    from rehab.team_mentoring import active_member, is_intern
    return bool(S.can_use_account(frappe.session.user, doc.company) and not is_intern(frappe.session.user) and
                ((item and item.returned_to == frappe.session.user) or (team.team_lead == frappe.session.user and active_member(team, frappe.session.user, getdate(), getdate()))))


def display(doc, lock=False, scope=None):
    from rehab import booking_authorization, booking_console, booking_handoff

    context, item = routing(doc, lock); latest = context["history"][-1] if context["history"] else None
    assigned = latest if latest and latest.action == "Set" else None
    issue = invalid_assignment(doc, assigned)
    if item and not frappe.db.get_value(Q.TEAM,item.origin_team,"enabled"):
        issue = "原待分派治疗组已停用，请重新分派或撤回待办。"
    state = "Returned" if item and item.status == "Returned" or issue else "Pending" if item else "Assigned" if assigned else "Unassigned"
    team_name = assigned.therapy_team if assigned else item.origin_team if item else None
    readable_team = bool(team_name and _visible_link(Q.TEAM, team_name))
    names = person_labels(doc, [assigned.assigned_to] if assigned and (scope is None or readable_team) else [], scope)
    try:
        total = counts(doc, lock); reason = source_error(doc, lock)
    except frappe.ValidationError as error:
        total = dict(planned=doc.sessions_planned, used=None, remaining=None, reserved=None, completed=None); reason = str(error)
    writable = managed(doc, item, context, scope)
    handoff_date = None
    block = issue or reason or booking_handoff.blocker(item.status if item else None, assigned)
    if not block and total["remaining"]:
        block = booking_authorization.error(doc, lock)
        if not block:
            first = max(now_datetime(), get_datetime(doc.start_date), get_datetime(assigned.effective_from))
            until = get_datetime(doc.end_date) + timedelta(days=1) if doc.end_date else None
            points, _, block = booking_console.routing_window(doc, context["history"], first, until)
            if points:
                handoff_date = str(points[0][0].date())
    can_book = bool(handoff_date and booking_console.can_book())
    value = {k: doc.get(k) for k in ORDER_FIELDS if k != "clinical_notes"}
    value.update(name=doc.name, modified=str(doc.modified), starts_on=str(doc.start_date), ends_on=str(doc.end_date) if doc.end_date else None,
                 dispatch_status=state, responsibility=names.get(assigned.assigned_to,"无权查看") if assigned else "未分派", assigned_to=assigned.assigned_to if assigned and assigned.assigned_to in names else None,
                 team=team_name if readable_team else None, team_label=frappe.db.get_value(Q.TEAM,team_name,"team_name") if readable_team else "无权查看" if team_name else "未指定",
                 effective_from=str(assigned.effective_from) if assigned else None, pending_effect=bool(assigned and get_datetime(assigned.effective_from)>now_datetime()), assignment_token=context["token"], pending_name=item.name if item else None,
                 counts=total, notice=issue or reason, can_assign=writable and not reason and bool(total["remaining"]), can_clear=writable and bool(assigned), can_withdraw=writable and bool(item), can_enqueue=(scope is None or writable) and P.native("create") and not item and not assigned and not reason and bool(total["remaining"]),
                 can_book=can_book, booking_stage=booking_handoff.stage(total, block),
                 booking_date=handoff_date, booking_notice=block if total["remaining"] else None)
    from rehab.doctor_order_sources import receiving_team
    requested=receiving_team(doc)
    value.update(requested_team_label=requested["label"] if requested else "未指定")
    role = execution.from_order(doc)
    if role != execution.DEFAULT:
        value["execution_role_label"] = execution.LABELS.get(role, role)
    return value


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_options():
    access()
    scope = department_lead_scope()
    return A.no_store(dict(
        **lead_choices(scope),
        can_route_consults=bool(scope),
        timezone=frappe.get_system_settings("time_zone"),
        site_now=str(now_datetime()),
        can_write=scope != () and P.native("write") and P.native("create", P.RULE),
        can_filter_therapist=scope is None and A.can("User", "read") and "full_name" in A.fields("User", ("full_name",)),
    ))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def references(kind,keyword=""):
    access()
    choices={"therapy":("Therapy Type","name"),"team":(Q.TEAM,"team_name"),"person":("User","full_name")}
    if not isinstance(kind,str) or kind not in choices:A.fail("筛选类型无效。")
    dt,label=choices[kind];A.require(dt,"read")
    if label!="name" and label not in A.fields(dt,(label,)):A.fail("缺少筛选名称字段权限。",frappe.PermissionError)
    scope = department_lead_scope()
    if scope == () or (scope and kind == "person"):
        return A.no_store([])
    filters = dict(company=scope[0], department=scope[1]) if scope and kind == "team" else {}
    return A.no_store([dict(value=r.name,label=r.get(label) or r.name) for r in A.query(dt,fields=list(set(("name",label))),filters=filters,or_filters={"name":["like",A.like(A.text(keyword,120,empty=True))],label:["like",A.like(A.text(keyword,120,empty=True))]},limit=50,order_by=label)])


class QualityLimitExceeded(Exception):
    """A partial set cannot support duplicate checks or a meaningful analysis."""


def _classified_orders(keyword="", company="", department="", care_setting="", therapy_type="", team="", therapist="", view="all", *, quality_window=None):
    access(); filters={}
    scope = department_lead_scope()
    if scope == ():
        return []
    if scope:
        if (company and company != scope[0]) or (department and department != scope[1]):
            A.fail("仅可查询本人所属机构和医疗科室的分派。", frappe.PermissionError)
        company, department = scope
    # Restrict native sources before classifying or paginating. Count and
    # appointment details are loaded only for the selected page, not every order.
    for dt,field,value in (("Patient","patient",""),("Company","company",company),("Medical Department","clinical_department",department),("Therapy Type","therapy_type",therapy_type)):
        A.require(dt,"read")
        filters[field]=A.checked(dt,value).name if value else ["in",[r.name for r in A.query(dt,fields=["name"],limit=None)]]
    if care_setting:
        if care_setting not in ("Outpatient","Inpatient","Bedside"):A.fail("就诊场景无效。")
        filters["care_setting"]=care_setting
    if view not in ("pending","assigned","returned","all"):A.fail("分派视图无效。")
    keyword=A.text(keyword,120,empty=True)
    search = {"name":["like",A.like(keyword)],"patient_name":["like",A.like(keyword)],"patient":["like",A.like(keyword)]} if keyword else None
    if quality_window:
        start, today = quality_window
        filters.update(status=["in", ["Authorized", "Pending Review", "Awaiting Signature", "Rejected"]],
                       start_date=["<=", today])
        search = [["end_date", ">=", start], ["end_date", "is", "not set"], ["start_date", ">=", start]]
    rows=A.query(P.ORDER,fields=["name","company","clinical_department","patient","therapy_type","status"],filters=filters,or_filters=search,order_by="modified desc,name",limit=201 if quality_window else 10001)
    if quality_window and len(rows) > 200:
        raise QualityLimitExceeded
    if len(rows)>10000:A.fail("医嘱超过10000条，请按机构、科室或患者缩小范围。")
    if not rows:return []
    names=tuple(r.name for r in rows)
    latest={r.rehab_order:r for r in frappe.db.sql("select r.* from `tabRehab Assignment Rule` r join (select rehab_order,max(revision) revision from `tabRehab Assignment Rule` where rehab_order in %s group by rehab_order) last on last.rehab_order=r.rehab_order and last.revision=r.revision",(names,),as_dict=True)}
    pending={r.open_order:r for r in frappe.get_all(P.ITEM,filters={"open_order":["in",names]},fields=["name","open_order","origin_team","status"])}
    readable_teams={r.name for r in A.query(Q.TEAM,fields=["name"],limit=None)}
    selected=[]
    for row in rows:
        rule=latest.get(row.name);rule=rule if rule and rule.action=="Set" else None
        item=pending.get(row.name)
        if item and item.origin_team not in readable_teams:continue
        invalid=invalid_assignment(row,rule) if rule else ""
        if item and not frappe.db.get_value(Q.TEAM,item.origin_team,"enabled"):invalid="停用治疗组"
        state="Returned" if invalid or item and item.status=="Returned" else "Pending" if item else "Assigned" if rule else "Unassigned"
        category = "returned" if state == "Returned" else "assigned" if state == "Assigned" else (
            "pending" if row.status in ("Pending Review", "Awaiting Signature", "Authorized") else None
        )
        if view != "all" and category != view:continue
        if team and (rule.therapy_team if rule else item.origin_team if item else None)!=team:continue
        if therapist and (not rule or rule.assigned_to!=therapist or not _visible_link("User",rule.assigned_to)):continue
        selected.append((row.name, category))
    return selected


def _handoff_counts():
    orders = _classified_orders()
    return {key: sum(category == view for _, category in orders)
            for key, view in (("dispatch", "pending"), ("returned", "returned"))}


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_orders(keyword="", company="", department="", care_setting="", therapy_type="", team="", therapist="", view="pending", current=1, page_size=20):
    selected = _classified_orders(keyword, company, department, care_setting, therapy_type, team, therapist, view)
    if not selected:return A.no_store(dict(data=[],total=0,success=True))
    size=A.integer(page_size);offset=(A.integer(current,1,100000)-1)*size
    scope = department_lead_scope()
    data=[display(order(name, scope=scope),scope=scope) for name, _ in selected[offset:offset+size]]
    return A.no_store(dict(data=data,total=len(selected),success=True))


@frappe.whitelist(methods=["GET"])
def get_booking_handoff(name):
    """Read back the committed assignment, without returning notes or task identifiers."""
    scope = department_lead_scope()
    row = display(order(name, scope=scope), scope=scope)
    return A.no_store({key: row[key] for key in (
        "name", "booking_stage", "booking_notice", "booking_date", "can_book",
        "responsibility", "counts", "starts_on", "effective_from",
    )})


@frappe.whitelist(allow_guest=True, methods=["GET"])
def get_detail(name):
    doc = order(name)
    scope = department_lead_scope()
    value = display(doc, scope=scope)
    context, _ = routing(doc)
    teams = {r.therapy_team for r in context["history"] if r.therapy_team}
    team_names = {team: frappe.db.get_value(Q.TEAM, team, "team_name") for team in teams
                  if _visible_link(Q.TEAM, team)}
    people = person_labels(doc, [r.assigned_to for r in context["history"]
                                 if scope is None or r.therapy_team in team_names], scope)
    history = []
    for r in reversed(context["history"]):
        person = "无权查看" if r.assigned_to else "—"
        if r.assigned_to and (scope is None or r.therapy_team in team_names):
            person = people.get(r.assigned_to, "无权查看")
        history.append(dict(
            name=r.name, revision=r.revision, action="分派责任" if r.action == "Set" else "解除分派",
            person=person, team=team_names.get(r.therapy_team, "无权查看") if r.therapy_team else "—",
            effective_from=str(r.effective_from), event_time=str(r.event_time), actor=r.actor, reason=r.reason,
        ))
    queue=[]
    for d in A.query(P.ITEM,fields=["name","status","reason","modified"],filters={"rehab_order":doc.name},order_by="modified desc",limit=100):queue.append(d)
    records=[]
    if A.can("Rehab Treatment Task","read") and set(("assigned_to","starts_at","ends_at","status")).issubset(A.fields("Rehab Treatment Task",("assigned_to","starts_at","ends_at","status"))):
        fields = ["name", "assigned_to", "starts_at", "ends_at", "status"]
        filters = {"rehab_order":doc.name, "patient":doc.patient, "company":doc.company,
                   "department":doc.clinical_department, "therapy_type":doc.therapy_type}
        if scope == (doc.company, doc.clinical_department):
            records = frappe.get_all("Rehab Treatment Task", fields=fields, filters=filters,
                                     order_by="starts_at desc", limit_page_length=100)
        else:
            records = A.query("Rehab Treatment Task", fields=fields, filters=filters,
                              order_by="starts_at desc", limit=100)
        names=person_labels(doc,[r.assigned_to for r in records],scope)
        records=[dict(name=r.name,person=names.get(r.assigned_to,"无权查看"),starts_at=str(r.starts_at),ends_at=str(r.ends_at),status=r.status) for r in records]
    project=A.checked("Therapy Type",doc.therapy_type)
    return A.no_store(dict(row=value,clinical_notes=doc.clinical_notes,history=history,queue=queue,tasks=records,therapy=dict(name=project.name,modified=str(project.modified),default_duration=project.get("default_duration") if "default_duration" in A.fields("Therapy Type",("default_duration",)) else None)))


def effective_at(doc, value):
    try:at=get_datetime(value)
    except (ValueError,TypeError):A.fail("生效时间格式无效。")
    if not value or at<now_datetime()-timedelta(minutes=1) or at<get_datetime(doc.start_date) or doc.end_date and at.date()>getdate(doc.end_date):
        A.fail("生效时间须在当前时间之后，并在医嘱有效期内。")
    return at


@frappe.whitelist(allow_guest=True, methods=["GET"])
def teams(name,keyword=""):
    doc=order(name)
    from rehab.team_mentoring import active_member
    day = max(getdate(), getdate(doc.start_date))
    role = execution.from_order(doc)
    rows = A.query(
        Q.TEAM, fields=["name", "team_name"], filters=dict(enabled=1, company=doc.company, department=doc.clinical_department),
        or_filters={"team_name": ["like", A.like(A.text(keyword, 120, empty=True))]}, limit=50, order_by="team_name",
    )
    options = []
    for row in rows:
        team = A.checked(Q.TEAM, row.name)
        recommended = any(
            active_member(team, user, day, day) and execution.matches(user, role)
            and S.can_use_account(user, doc.company) and S.allowed(user, doc.company, doc.therapy_type)
            for user in {member.therapist for member in team.members}
        )
        options.append(dict(value=row.name, label=row.team_name, recommended=recommended))
    return A.no_store(sorted(options, key=lambda option: not option["recommended"]))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def people(name,team,effective_from,keyword=""):
    from rehab.team_mentoring import active_member

    doc = order(name)
    scope = department_lead_scope()
    at = effective_at(doc, effective_from)
    team = A.checked(Q.TEAM, team)
    check_team(doc, team)
    members = {row.therapist for row in team.members if row.therapist}
    keyword = A.text(keyword,120,empty=True)
    if scope is None:
        from rehab.staff_project_console import visible_users
        names = [(row.name,row.get("full_name") or row.name) for row in visible_users(keyword)
                 if row.name in members]
    else:
        context, item = routing(doc)
        if not managed(doc, item, context, scope):
            A.fail("仅可查询本人负责科室中有权分派的医嘱。", frappe.PermissionError)
        day = at.date()
        candidates = person_labels(doc,[user for user in members if active_member(team,user,day,day)],scope)
        query = keyword.casefold()
        names = sorted(((user,label) for user,label in candidates.items() if query in label.casefold() or query in user.casefold()),
                       key=lambda row: (row[1],row[0]))
    result = []
    for user, label in names:
        messages = list(frappe.local.message_log or [])
        try:
            target(doc, user, team, at, scope=scope)
            result.append(dict(value=user, label=label))
        except (frappe.ValidationError,frappe.PermissionError):pass
        finally:frappe.local.message_log=messages
        if len(result)==50:break
    hints = estimates(doc, team, [row["value"] for row in result], at)
    for row in result:
        row.update(hints[row["value"]])
    return A.no_store(sorted(result, key=priority))


def compile_change(data,lock=False):
    doc=order(A.text(data.get("name")),lock);A.version(doc,data.get("modified"));context,item=routing(doc,lock)
    scope=department_lead_scope()
    R.check_token(context["history"],data.get("assignment_token"))
    if scope is not None and scope != (doc.company,doc.clinical_department):
        A.fail("仅可分派本人所属机构和医疗科室的医嘱。",frappe.PermissionError)
    if not managed(doc,item,context,scope):A.fail("缺少分派修改权限，或不在本组办理范围内。",frappe.PermissionError)
    if lock and item:item=A.checked(P.ITEM,item.name,"write",lock=True)
    action=data.get("action");latest=context["history"][-1] if context["history"] else None
    assigned=latest if latest and latest.action=="Set" else None
    if action not in ACTIONS:A.fail("分派操作无效。")
    after={};messages=[]
    if action in ("assign","adjust","enqueue"):
        error=source_error(doc,lock)
        if error:A.fail(error)
        if not counts(doc,lock)["remaining"]:A.fail("没有剩余可预约次数。")
        team=A.checked(Q.TEAM,A.text(data.get("team")),lock=lock)
        if action=="enqueue":
            if not P.native("create") or item or assigned:A.fail("当前医嘱不能新建治疗组待分派记录。")
            if not team.enabled or not team.team_lead or (team.company,team.department)!=(doc.company,doc.clinical_department):A.fail("治疗组须启用、同机构科室且已指定组长。")
            after=dict(team=team.name,team_label=team.team_name,responsibility="待组长分派")
        else:
            if (action=="assign" and assigned) or (action=="adjust" and not assigned):A.fail("分派状态已经变化，请刷新。")
            at=effective_at(doc,data.get("effective_from"))
            user=A.text(data.get("therapist"))
            target(doc,user,team,at,lock,scope)
            if not P.native("create"):
                original=item.origin_team if item else assigned.therapy_team
                if team.name!=original:A.fail("组长只能在本组分派，跨组办理需要完整分派权限。",frappe.PermissionError)
            if assigned and assigned.assigned_to==user and assigned.therapy_team==team.name and get_datetime(assigned.effective_from)==at:A.fail("分派内容未变化。")
            after=dict(team=team.name,team_label=team.team_name,therapist=user,responsibility=person_labels(doc,[user],scope).get(user,user),effective_from=str(at))
            load = estimates(doc, team, [user], at)[user]
            after.update(load)
            if load["availability"] not in ("gap", "no_staff"):
                messages.append("医嘱有效期内的近期班次尚未查到完整空档。本次仅指定责任人，预约时需重新核对排班和冲突。")
    elif action=="clear":
        if not assigned:A.fail("当前没有可解除的分派。")
        after=dict(responsibility="未分派",effective_from=str(min(get_datetime(r.effective_from) for r in context["history"])))
    elif not item:A.fail("当前没有可撤回的待办。")
    if doc.status!="Authorized":messages.append("医嘱尚未完成授权；本次只准备责任分派，不能据此执行治疗或计费。")
    if counts(doc,lock)["used"]:messages.append("已有预约和治疗记录保持原责任人；涉及改派的任务须单独办理影响确认和交接。")
    report=dict(action=action,action_label=ACTIONS[action],before=display(doc,lock,scope),after=after,warnings=messages,can_confirm=True)
    state=dict(order=str(doc.modified),assignment=context["token"],item=dict(name=item.name,modified=str(item.modified),status=item.status) if item else None,after=after,counts=counts(doc,lock),warnings=messages)
    return doc,context,item,report,digest(state)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
def preview_change(data):
    data=A.payload(data,("name","modified","assignment_token","action","team","therapist","effective_from","reason"))
    if not isinstance(data.get("action"),str) or data["action"] not in ACTIONS:A.fail("分派操作无效。")
    extras={"assign":{"team","therapist","effective_from"},"adjust":{"team","therapist","effective_from"},"enqueue":{"team"},"clear":set(),"withdraw":set()}
    if set(data)-{"name","modified","assignment_token","action","reason"}-extras[data["action"]]:A.fail("提交包含不适用的分派字段。",frappe.PermissionError)
    data["reason"]=A.text(data.get("reason"),1000)
    _,_,_,report,fingerprint=compile_change(data)
    token=frappe.generate_hash(length=40)
    frappe.cache.set_value("rehab_dispatch:"+token,dict(user=frappe.session.user,sid=frappe.session.sid,intent=data,digest=fingerprint),expires_in_sec=300)
    return A.no_store(dict(report,token=token))


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
def confirm_change(data):
    data=A.payload(data,("token",));token=A.text(data.get("token"),40);cached=frappe.cache.get_value("rehab_dispatch:"+token)
    if not cached or (cached["user"],cached["sid"])!=(frappe.session.user,frappe.session.sid):A.fail("预览失效，请重新预览。",frappe.PermissionError)
    doc,context,item,report,fingerprint=compile_change(cached["intent"],True)
    if fingerprint!=cached["digest"]:A.fail("分派或业务条件已经变化，请重新预览。")
    action=report["action"];after=report["after"];reason=cached["intent"]["reason"]
    if action=="enqueue":
        value=frappe.get_doc(dict(doctype=P.ITEM,rehab_order=doc.name,company=doc.company,department=doc.clinical_department,patient=doc.patient,origin_team=after["team"]))
        A.require(P.ITEM,"create",value);Q.save(value,"Pending",reason)
    elif action=="withdraw":Q.save(item,"Withdrawn",reason)
    else:
        result=R.append(doc,"Clear" if action=="clear" else "Set",after["effective_from"],context["token"],reason,assigned_to=after.get("therapist"),team_mode="Fixed",therapy_team=after.get("team"))
        if item and action!="clear":
            item.update(dict(assigned_to=after["therapist"],assigned_team=after["team"],assignment_rule=result["history"][-1].name));Q.save(item,"Dispatched",reason)
    A.audit(doc,ACTIONS[action],reason)
    frappe.cache.delete_value("rehab_dispatch:"+token)
    return A.no_store(dict(name=doc.name,action=action))


def legacy_change(token, expected):
    cached=frappe.cache.get_value("rehab_dispatch:"+str(token or ""))
    if not cached or any(cached["intent"].get(k)!=v for k,v in expected.items()):
        A.fail("请在新前端治疗分派中预览并确认后办理。",frappe.PermissionError)
    return confirm_change(dict(token=token))
