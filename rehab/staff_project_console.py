"""Native-permission personnel/project maintenance over the existing scope master."""
from rehab.function_access import requires_supervision, business_whitelist

from html import unescape
import re

import frappe

from rehab import charge_access as A, staff_project_scope as S
from rehab.scheduling_writes import atomic_task_action, controlled_write

FIELDS = ("company", "therapist", "scope_mode", "mentor", "projects", "change_reason")
CHILD_FIELDS = ("therapy_type", "allowed")


def access(write=False):
    A.require(S.SCOPE, "read")
    if not set(FIELDS).issubset(A.fields(S.SCOPE, FIELDS)) or not set(CHILD_FIELDS).issubset(
        A.fields(S.ITEM, CHILD_FIELDS, parent=S.SCOPE)
    ):
        A.fail("缺少人员项目对照字段读取权限。", frappe.PermissionError)
    if write and (
        not set(FIELDS).issubset(A.fields(S.SCOPE, FIELDS, "write"))
        or not set(CHILD_FIELDS).issubset(A.fields(S.ITEM, CHILD_FIELDS, "write", parent=S.SCOPE))
    ):
        A.fail("缺少人员项目对照字段修改权限。", frappe.PermissionError)


def rights():
    writable = set(FIELDS).issubset(A.fields(S.SCOPE, FIELDS, "write")) and set(
        CHILD_FIELDS
    ).issubset(A.fields(S.ITEM, CHILD_FIELDS, "write", parent=S.SCOPE))
    return dict(
        can_create=writable and A.can(S.SCOPE, "create"),
        can_write=writable and A.can(S.SCOPE, "write"),
    )


def visible_users(keyword=""):
    A.require("User", "read")
    fields = A.fields("User", ["full_name"])
    kwargs = {}
    if keyword:
        kwargs["or_filters"] = {
            f: ["like", A.like(keyword)]
            for f in ["name", *(["full_name"] if "full_name" in fields else [])]
        }
    return A.query("User", fields=["name", *fields], limit=None, **kwargs)


def project_rows(names=None, keyword="", active=False):
    from rehab.project_availability import active_filters

    A.require("Therapy Type", "read")
    fields = A.fields("Therapy Type", ["rehab_treatment_code", "rehab_display_label"])
    filters = {"name": ["in", names]} if names is not None else {}
    if active:
        filters.update(active_filters())
    kwargs = {}
    if keyword:
        kwargs["or_filters"] = {f: ["like", A.like(keyword)] for f in ["name", *fields]}
    return A.query(
        "Therapy Type",
        fields=["name", *fields],
        filters=filters,
        limit=None,
        order_by="name",
        **kwargs,
    )


def project_label(row):
    return row.get("rehab_display_label") or row.name


def companies():
    A.require("Company", "read")
    return A.query("Company", fields=["name"], order_by="name", limit=None)


@business_whitelist(allow_guest=True, methods=["GET"])
def get_options():
    access()
    A.require("User", "read")
    A.require("Therapy Type", "read")
    return A.no_store(
        dict(**rights(), companies=[dict(value=r.name, label=r.name) for r in companies()])
    )


def company_checked(company):
    return A.checked("Company", company).name


def checked_scope(company, therapist):
    name = S.key(company, therapist)
    return A.checked(S.SCOPE, name) if frappe.db.exists(S.SCOPE, name) else None


def person_labels(users):
    names_readable = "full_name" in A.fields("User", ["full_name"])
    result = {
        r.name: dict(person=(r.get("full_name") if names_readable else None) or r.name)
        for r in users
    }
    # A personnel account is the scheduling identity. Additional practitioner
    # department labels are returned only when the source fields are readable.
    if (
        result
        and A.can("Healthcare Practitioner", "read")
        and {"user_id", "department"}.issubset(
            A.fields("Healthcare Practitioner", ["user_id", "department"])
        )
    ):
        for row in A.query(
            "Healthcare Practitioner",
            fields=["user_id", "department"],
            filters={"user_id": ["in", list(result)]},
            limit=None,
            order_by="name",
        ):
            if row.department:
                result[row.user_id].setdefault("departments", []).append(row.department)
    return result


@business_whitelist(allow_guest=True, methods=["GET"])
def search_options(company, kind, keyword=""):
    access()
    company = company_checked(company)
    if kind in ("project", "project_all"):
        return A.no_store(
            [
                dict(value=r.name, label=project_label(r), code=r.get("rehab_treatment_code"))
                for r in project_rows(keyword=keyword, active=kind == "project")[:50]
            ]
        )
    if kind not in ("person", "mentor"):
        A.fail("查询类型无效。")
    result = []
    for row in visible_users(keyword):
        if not S.can_use_account(row.name, company):
            continue
        if kind == "mentor" and (
            requires_supervision(row.name)
            or (S.profile(company, row.name) and S.profile(company, row.name).mentor)
        ):
            continue
        name = S.key(company, row.name)
        if frappe.db.exists(S.SCOPE, name) and not A.query(
            S.SCOPE, fields=["name"], filters={"name": name}, limit=1
        ):
            continue
        profile = checked_scope(company, row.name)
        result.append(
            dict(
                value=row.name,
                label=row.get("full_name") or row.name,
                modified=str(profile.modified) if profile else None,
                is_intern=requires_supervision(row.name),
            )
        )
        if len(result) == 50:
            break
    return A.no_store(result)


def scopes(company, keyword=""):
    company = company_checked(company)
    users = visible_users(keyword)
    rows = A.query(
        S.SCOPE,
        fields=["name", "company", "therapist", "scope_mode", "modified"],
        filters={"company": company, "therapist": ["in", [u.name for u in users]]},
        limit=None,
        order_by="modified desc,name",
    )
    return rows, person_labels(users)


def present(doc):
    projects = {r.name: r for r in project_rows([r.therapy_type for r in doc.projects])}
    return dict(
        name=doc.name,
        company=doc.company,
        therapist=doc.therapist,
        scope_mode=doc.scope_mode,
        mentor=doc.mentor,
        modified=str(doc.modified),
        projects=[
            dict(
                value=r.therapy_type,
                label=project_label(projects[r.therapy_type]),
                allowed=int(r.allowed),
            )
            for r in doc.projects
            if r.therapy_type in projects
        ],
        hidden_links=any(r.therapy_type not in projects for r in doc.projects),
        can_edit=A.can(S.SCOPE, "write", doc) and rights()["can_write"],
    )


@business_whitelist(allow_guest=True, methods=["GET"])
def get_profiles(company, current=1, page_size=20, keyword="", scope_mode=""):
    access()
    rows, labels = scopes(company, keyword)
    if scope_mode:
        if scope_mode not in S.MODES:
            A.fail("范围方式无效。")
        rows = [r for r in rows if r.scope_mode == scope_mode]
    start = (A.integer(current, 1, 1000000) - 1) * A.integer(page_size)
    result = []
    for row in rows[start : start + A.integer(page_size)]:
        value = present(frappe.get_doc(S.SCOPE, row.name))
        value.update(labels[row.therapist])
        value["project_count"] = sum(r["allowed"] for r in value["projects"])
        value["projects"] = [r for r in value["projects"] if r["allowed"]][:5]
        result.append(value)
    return A.no_store(dict(data=result, total=len(rows), success=True))


@business_whitelist(allow_guest=True, methods=["GET"])
def get_pairs(company, therapy_type="", current=1, page_size=20, keyword="", status=""):
    access()
    if not therapy_type:
        company_checked(company)
        return A.no_store(dict(data=[], total=0, success=True))
    A.checked("Therapy Type", therapy_type)
    rows, labels = scopes(company, keyword)
    if status not in ("", "Allowed", "Removed"):
        A.fail("对照状态无效。")
    result = []
    for row in rows:
        doc = frappe.get_doc(S.SCOPE, row.name)
        relation = next((r for r in doc.projects if r.therapy_type == therapy_type), None)
        if relation is None or (status and bool(relation.allowed) != (status == "Allowed")):
            continue
        result.append(
            dict(
                name=doc.name,
                modified=str(doc.modified),
                therapist=doc.therapist,
                company=doc.company,
                scope_mode=doc.scope_mode,
                therapy_type=therapy_type,
                status="Allowed" if relation.allowed else "Removed",
                can_edit=A.can(S.SCOPE, "write", doc) and rights()["can_write"],
                **labels[doc.therapist],
            )
        )
    start = (A.integer(current, 1, 1000000) - 1) * A.integer(page_size)
    return A.no_store(
        dict(data=result[start : start + A.integer(page_size)], total=len(result), success=True)
    )


@business_whitelist(allow_guest=True, methods=["GET"])
def get_profile(company, therapist):
    access()
    company_checked(company)
    user = A.checked("User", therapist)
    doc = checked_scope(company, therapist)
    if not doc and not S.can_use_account(therapist, company):
        A.fail("请选择本机构有效的康复治疗师。")
    value = (
        present(doc)
        if doc
        else dict(
            company=company,
            therapist=therapist,
            scope_mode="Restricted",
            mentor=None,
            modified=None,
            projects=[],
            hidden_links=False,
            can_edit=rights()["can_create"],
        )
    )
    value.update(person_labels([user]).get(therapist, {}))
    value["is_intern"] = requires_supervision(therapist)
    value["change_reason"] = doc.change_reason if doc else ""
    return A.no_store(value)


def edit(company, therapist, modified):
    access(write=True)
    company = company_checked(company)
    A.checked("User", therapist)
    S.lock_account(therapist)
    doc = S.profile(company, therapist, lock=True)
    if doc:
        A.checked(S.SCOPE, doc.name, "write")
        A.version(doc, modified)
    else:
        A.require(S.SCOPE, "create")
        if modified:
            A.fail("人员项目范围已变化，请刷新后重试。", frappe.TimestampMismatchError)
        doc = frappe.get_doc(
            dict(
                doctype=S.SCOPE,
                scope_key=S.key(company, therapist),
                company=company,
                therapist=therapist,
                scope_mode="Restricted",
            )
        )
    return doc


def project_checked(name, grant=False):
    doc = A.checked("Therapy Type", name)
    if grant:
        from rehab.project_availability import require_active

        require_active([doc.name])
    return doc.name


def save(doc, reason, action):
    doc.change_reason = A.text(reason, 1000)
    with S.managed_write(doc.scope_key):
        doc.save()
    A.audit(doc, action, doc.change_reason)


@business_whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
def save_profile(data):
    data = A.payload(
        data, ("company", "therapist", "modified", "scope_mode", "mentor", "projects", "reason")
    )
    doc = edit(A.text(data.get("company")), A.text(data.get("therapist")), data.get("modified"))
    before = {r.therapy_type for r in doc.projects if r.allowed}
    projects = data.get("projects")
    if (
        not isinstance(projects, list)
        or any(not isinstance(name, str) for name in projects)
        or len(projects) > 1000
        or len(set(projects)) != len(projects)
    ):
        A.fail("项目列表须为不重复的治疗项目，最多 1000 项。")
    for row in doc.projects:
        project_checked(row.therapy_type)
    chosen = {project_checked(name, name not in before) for name in projects}
    if doc.is_new() or chosen - before:
        if not S.can_use_account(doc.therapist, doc.company):
            A.fail("请选择本机构有效的康复治疗师。")
    mode = data.get("scope_mode", doc.scope_mode)
    if mode not in S.MODES or (
        mode == "Exceptions" and (doc.is_new() or doc.scope_mode != "Exceptions")
    ):
        A.fail("新配置须采用仅允许所选项目；历史开放范围可以保留或收窄。")
    mentor = data.get("mentor") or None
    if mentor != doc.mentor and mentor:
        A.checked("User", mentor)
        teacher = S.profile(doc.company, mentor, lock=True)
        if (
            mentor == doc.therapist
            or not S.can_use_account(mentor, doc.company)
            or requires_supervision(mentor)
            or (teacher and teacher.mentor)
        ):
            A.fail("带教老师须为同机构有效的非实习治疗师。")
    if requires_supervision(doc.therapist) and not mentor:
        A.fail("实习人员须保留有效的带教老师。")
    for row in doc.projects:
        row.allowed = int(row.therapy_type in chosen)
    existing = {r.therapy_type for r in doc.projects}
    for name in sorted(chosen - existing):
        doc.append("projects", dict(therapy_type=name, allowed=1))
    doc.scope_mode, doc.mentor = mode, mentor
    save(doc, data.get("reason"), "维护人员项目对照")
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))


@business_whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
def change_pair(data):
    data = A.payload(data, ("company", "therapist", "modified", "therapy_type", "action", "reason"))
    doc = edit(A.text(data.get("company")), A.text(data.get("therapist")), data.get("modified"))
    if doc.is_new() or data.get("action") not in ("allow", "remove"):
        A.fail("请先配置人员范围，再调整对照关系。")
    grant = data["action"] == "allow"
    project = project_checked(data.get("therapy_type"), grant)
    if grant and not S.can_use_account(doc.therapist, doc.company):
        A.fail("此人员当前不具备新对照的条件。")
    row = next((r for r in doc.projects if r.therapy_type == project), None)
    if not row:
        A.fail("该对照关系已变化，请刷新后重试。")
    row.allowed = int(grant)
    save(doc, data.get("reason"), "恢复人员项目对照" if grant else "解除人员项目对照")
    return A.no_store(dict(modified=str(doc.modified)))


@business_whitelist(allow_guest=True, methods=["POST"])
@atomic_task_action
@controlled_write
def add_people(data):
    data = A.payload(data, ("company", "therapy_type", "people", "reason"))
    company = A.text(data.get("company"))
    project = project_checked(data.get("therapy_type"), True)
    people = data.get("people")
    if not isinstance(people, list) or not 1 <= len(people) <= 100:
        A.fail("每次请选择 1 至 100 名人员。")
    people = [A.payload(r, ("therapist", "modified")) for r in people]
    if len({A.text(r.get("therapist")) for r in people}) != len(people):
        A.fail("人员不能重复。")
    for person in sorted(people, key=lambda r: r["therapist"]):
        doc = edit(company, person["therapist"], person.get("modified"))
        if not S.can_use_account(doc.therapist, company):
            A.fail("所选人员当前不具备新对照的条件。")
        if requires_supervision(doc.therapist) and not doc.mentor:
            A.fail("请先按人员配置实习人员的带教老师，再批量建立对照。")
        row = next((r for r in doc.projects if r.therapy_type == project), None)
        if row:
            row.allowed = 1
        else:
            doc.append("projects", dict(therapy_type=project, allowed=1))
        save(doc, data.get("reason"), "批量建立人员项目对照")
    return A.no_store(dict(saved=len(people)))


@business_whitelist(allow_guest=True, methods=["GET"])
def get_history(company, therapist):
    access()
    company_checked(company)
    A.checked("User", therapist)
    doc = checked_scope(company, therapist)
    if not doc:
        return A.no_store([])
    rows = frappe.get_all(
        "Comment",
        filters={"reference_doctype": S.SCOPE, "reference_name": doc.name, "comment_type": "Edit"},
        fields=["name", "creation", "owner", "content"],
        order_by="creation desc,name",
        limit_page_length=100,
    )
    return A.no_store(
        [
            dict(
                name=r.name,
                creation=r.creation,
                actor=r.owner,
                detail=unescape(re.sub(r"<[^>]*>", "", r.content or "")),
            )
            for r in rows
        ]
    )


def guard_pending(doc, old):
    if old and (
        doc.scope_mode,
        doc.mentor,
        [(r.therapy_type, int(r.allowed)) for r in doc.projects],
    ) == (old.scope_mode, old.mentor, [(r.therapy_type, int(r.allowed)) for r in old.projects]):
        return
    mentees = frappe.qb.get_query(
        S.SCOPE,
        filters={"company": doc.company, "mentor": doc.therapist},
        fields=["therapist"],
        ignore_permissions=True,
        for_update=True,
    ).run(as_dict=True)
    people = sorted({doc.therapist, *(r.therapist for r in mentees)})
    # Current locking reads must see a planner that committed while this edit
    # waited for the personnel lock, even under REPEATABLE READ isolation.
    tasks = frappe.db.sql(
        """select t.name,t.therapy_type from `tabRehab Treatment Task` t
        where t.company=%(company)s and t.status in ('Scheduled','Accepted') and
        (t.assigned_to in %(people)s or exists(select 1 from `tabRehab Task Collaborator` c
        where c.parent=t.name and c.parenttype='Rehab Treatment Task' and c.parentfield='rehab_collaborators'
        and c.therapist in %(people)s)) for update""",
        dict(company=doc.company, people=tuple(people)),
        as_dict=True,
    )
    if any(not S.local_rule(doc, r.therapy_type) for r in tasks) or (
        tasks and old and doc.mentor != old.mentor
    ):
        A.fail(
            "此变更会影响本人或带教人员的待执行任务，请先在任务业务中处理相关任务，再调整项目范围。"
        )
