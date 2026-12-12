"""Maintain native practitioner identities for the Rehab console."""

from contextvars import ContextVar

import frappe
from frappe.utils import now_datetime

from rehab import charge_access as A

TYPE = "Healthcare Practitioner"
REGISTRATION = "Rehab Medical Staff Registration"
COMPANY = "rehab_staff_company"
KIND = "rehab_staff_kind"
POST = "rehab_staff_post"
KINDS = ("Doctor", "Therapist", "Nurse", "Other")
EDIT = ("first_name", "last_name", KIND, COMPANY, "department", POST, "employee", "user_id")
FIELDS = (*EDIT, "status", "designation", "practitioner_name")
LINKS = {COMPANY: "Company", "department": "Medical Department", "employee": "Employee", "user_id": "User"}
WRITING = ContextVar("rehab_medical_staff_writing", default=False)


def ready():
    return frappe.get_meta(TYPE).has_field(KIND)


def _scope(source, applicable_for=TYPE):
    from frappe.core.doctype.user_permission.user_permission import get_user_permissions

    if frappe.session.user == "Administrator":
        return set()
    return {row.doc for row in get_user_permissions().get(source, [])
            if not row.applicable_for or row.applicable_for == applicable_for}


def _owned_company(doc):
    employee = doc.get("employee")
    employee_company = frappe.db.get_value("Employee", employee, "company") if employee else None
    return employee_company or doc.get(COMPANY)


def _employee_active(doc):
    employee = doc.get("employee")
    return not employee or frappe.db.get_value("Employee", employee, "status") == "Active"


def _in_scope(doc):
    for source, value in (("Company", _owned_company(doc)), ("Medical Department", doc.department)):
        allowed = _scope(source)
        if allowed and value not in allowed:
            A.fail("医务人员不在当前账号允许的机构或医疗科室范围。", frappe.PermissionError)


def native_guard(doc, method=None):
    if not ready() or WRITING.get() or frappe.session.user == "Administrator":
        return
    old = doc.get_doc_before_save()
    if any((doc.get(field) or "") != ((old and old.get(field)) or "") for field in (KIND, COMPANY, POST)):
        A.fail("康复人员类别、机构及岗位请在医务人员管理中维护。", frappe.PermissionError)
    if old and old.get(KIND) and any(doc.get(field) != old.get(field)
                                    for field in ("user_id", "employee", "department", "status")):
        A.fail("人员绑定、科室及启停请在医务人员管理中维护。", frappe.PermissionError)
    # The new default role grant is intended for the scoped console form. A
    # separate native writer role still retains its prior Healthcare workflow.
    right = "write" if old else "create"
    if _console_only(doc, right):
        A.fail("请通过医务人员管理维护该档案。", frappe.PermissionError)


def _console_only(doc, right):
    from rehab.system_admin_bootstrap import baseline

    roles = A.roles()
    limited = baseline()["role"]["role_name"]
    if limited in roles and not any(row.role in roles - {limited} and not row.permlevel
                                    and row.get(right) and (not row.if_owner or doc.owner == frappe.session.user)
                                    for row in doc.meta.permissions):
        return True
    return False


def protect_name(doc, method=None, *args, **kwargs):
    if ready() and (doc.get(KIND) or _console_only(doc, "write")):
        A.fail("医务人员档案用于业务追溯，记录编号不能改名或合并。")


class StaffPractitionerMixin:
    def validate_user_id(self):
        old = self.get_doc_before_save()
        # Permit stopping the personnel record after its account was disabled.
        # The binding remains intact and reactivation uses the native check.
        if (WRITING.get() and old and self.status == "Disabled" and self.user_id == old.user_id
                and frappe.db.exists("User", {"name": self.user_id, "enabled": 0})):
            return
        return super().validate_user_id()

    def on_update(self):
        if not WRITING.get():
            return super().on_update()
        old = self.get_doc_before_save()
        if self.user_id and (not old or old.user_id != self.user_id):
            # Healthcare's binding creates this exact native User Permission.
            # A scoped personnel maintainer may create it as part of a checked
            # binding, without gaining User Permission administration.
            from frappe.permissions import add_user_permission

            add_user_permission(TYPE, self.name, self.user_id, ignore_permissions=True)


def _identity_account(user):
    common = {"enabled": 1, "user_type": "System User"}
    return user not in (None, "", "Guest") and bool(
        frappe.db.exists("User", {"name": user, **common}))


LEAD_PROFILE_NOTICE = "请在人员管理中核对负责人唯一启用的医务人员档案、所属机构和医疗科室，以及本人的机构和科室访问权限。"


def lead_calendar_only():
    """An additional registration and booking job keeps its own authorized work area."""
    from rehab.role_catalog import BOOKING, LEAD, workstation_jobs

    jobs = workstation_jobs(A.roles())
    return LEAD in jobs and BOOKING not in jobs


def lead_calendar_scope():
    return department_lead_scope() if lead_calendar_only() else None


def lead_choices(scope):
    from rehab.team_console import options_for

    return dict(
        companies=options_for("Company") if scope is None else [dict(value=s, label=s) for s in scope[:1]],
        departments=options_for("Medical Department") if scope is None else [dict(value=s, label=s) for s in scope[1:]],
        scope_notice=LEAD_PROFILE_NOTICE if scope == () else "",
    )


def department_lead_scope():
    """Directory lookup rights do not widen the lead's operational department."""
    from rehab.assessment_api import _visible_link
    from rehab.role_catalog import LEAD, workstation_jobs

    user = frappe.session.user
    if user in ("Guest", "Administrator") or LEAD not in workstation_jobs(A.roles()):
        return None
    if not ready() or not _identity_account(user):
        return ()
    profiles = frappe.get_all(
        TYPE, filters={"user_id": user, "status": "Active"},
        fields=["department", "employee", COMPANY], limit=2,
    )
    if len(profiles) != 1 or not _employee_active(profiles[0]):
        return ()
    profile = profiles[0]
    company, department = _owned_company(profile), profile.department
    if not (_visible_link("Company", company, user) and _visible_link("Medical Department", department, user)):
        return ()
    return company, department


def _doctor_role(user):
    roles = set(frappe.get_roles(user)) & {"Physician", "Rehab Physician", "Rehab Clinical Reviewer"}
    return bool(roles and frappe.db.exists("Role", {"name": ["in", sorted(roles)], "disabled": 0}))


def doctor_ok(doc, company=""):
    kind = doc.get(KIND)
    if doc.status != "Active" or not doc.department or not _identity_account(doc.user_id) or not _employee_active(doc):
        return False
    if not kind:
        return True  # Existing unclassified records keep their prior eligibility.
    from rehab.medical_departments import enabled

    return (kind == "Doctor" and _doctor_role(doc.user_id) and enabled(doc.department)
            and (not company or company == _owned_company(doc)))


def doctor_account(user, company=""):
    if not ready():
        return bool(frappe.db.exists(TYPE, {"user_id": user, "status": "Active"}))
    row = frappe.db.get_value(TYPE, {"user_id": user}, ["status", "department", "user_id", "employee", KIND, COMPANY], as_dict=True)
    return bool(row and (row.status == "Active" and _employee_active(row)
                         if not row.get(KIND) else doctor_ok(row, company)))


def visit_candidates(department=""):
    filters = {"status": "Active"}
    if department:
        filters["department"] = department
    if not ready():
        return filters
    person = frappe.qb.DocType(TYPE)
    scope = (person.status == "Active") & (person[KIND].isnull() | person[KIND].isin(("", "Doctor")))
    return scope & (person.department == department) if department else scope


def therapist_available(user, company):
    if not ready():
        return True
    row = frappe.db.get_value(TYPE, {"user_id": user}, ["status", "department", "employee", KIND, COMPANY], as_dict=True)
    if not row:
        return True  # Legacy scheduling users need not be re-registered.
    if row.status != "Active" or not _employee_active(row):
        return False
    if not row.get(KIND):
        return True
    from rehab.medical_departments import enabled

    return row.get(KIND) == "Therapist" and _owned_company(row) == company and enabled(row.department)


def guard_encounter(doc, method=None):
    old = doc.get_doc_before_save()
    if not ready() or not doc.practitioner or doc.docstatus == 2:
        return
    if old and (doc.practitioner, doc.company) == (old.practitioner, old.company):
        return
    doctor = frappe.get_doc(TYPE, doc.practitioner, for_update=True)
    if (doctor.get(KIND) or doctor.employee) and not doctor_ok(doctor, doc.company):
        A.fail("请选择当前机构内符合接诊条件的启用医生。")


def _doc(name, right="read", lock=False):
    doc = A.checked(TYPE, name, right, lock=lock)
    _in_scope(doc)
    return doc


class DirectoryReadQuery(A.ReadQuery):
    def get_doctype_link_fields(self, doctype=None):
        fields = super().get_doctype_link_fields(doctype)
        if (doctype or self.permission_doctype) == TYPE:
            # Drop only the synthetic link to the record's own identity. All
            # actual links, owner checks and permission query hooks still apply.
            return [field for field in fields if field.get("fieldname") != "name"]
        return fields


def _directory_profile(right="read"):
    if not frappe.db.exists("DocType", REGISTRATION) or not A.can(REGISTRATION, "read"):
        return None
    if right == "write" and not A.can(REGISTRATION, "write"):
        return None
    if not A.can("Company", "read") or not A.can("Medical Department", "read"):
        return None
    return _own_scope_profile()


def directory_select(profile, *, filters, **kwargs):
    if not profile:
        return A.ReadQuery().get_query(table=TYPE, filters=filters, ignore_permissions=False,
                                       db_query_compat=True, **kwargs)
    person = frappe.qb.DocType(TYPE)
    employee = frappe.qb.DocType("Employee")
    companies = A.ReadQuery().get_query(table="Company", fields=["name"], ignore_permissions=False, db_query_compat=True)
    departments = A.ReadQuery().get_query(table="Medical Department", fields=["name"], ignore_permissions=False, db_query_compat=True)
    hr = frappe.qb.from_(employee).select(employee.name).where(employee.company.isin(companies))
    unbound = person.employee.isnull() | (person.employee == "")
    company_scope = person.employee.isin(hr) | (unbound & person[COMPANY].isin(companies))
    if not (_scope("Company") or _scope("Company", "Company")):
        # Legacy native records may have a department without a company.
        legacy = person[KIND].isnull() | (person[KIND] == "")
        no_company = person[COMPANY].isnull() | (person[COMPANY] == "")
        company_scope |= unbound & legacy & no_company
    filters &= ((company_scope & person.department.isin(departments)) | (person.name == profile))
    return DirectoryReadQuery().get_query(table=TYPE, filters=filters, ignore_permissions=False,
                                          db_query_compat=True, **kwargs)


def _directory_query(profile, *, filters, **kwargs):
    return directory_select(profile, filters=filters, **kwargs).run(as_dict=True)


def directory_scope():
    person = frappe.qb.DocType(TYPE)
    employee = frappe.qb.DocType("Employee")
    filters = person.name.notnull()
    companies = sorted(_scope("Company"))
    departments = sorted(_scope("Medical Department"))
    if companies:
        employee_ids = frappe.qb.from_(employee).select(employee.name).where(employee.company.isin(companies))
        unbound = person.employee.isnull() | (person.employee == "")
        filters &= person.employee.isin(employee_ids) | (unbound & person[COMPANY].isin(companies))
    if departments:
        filters &= person.department.isin(departments)
    return filters


def _directory_doc(name, right="read", lock=False):
    A.require(TYPE, "read")
    profile = _directory_profile()
    if not profile:
        return _doc(name, right, lock=lock)
    name = A.text(name)
    person = frappe.qb.DocType(TYPE)
    if not _directory_query(profile, filters=person.name == name, fields=["name"], limit=1):
        A.fail("当前账号无权访问此医务人员档案。", frappe.PermissionError)
    doc = frappe.get_doc(TYPE, name, for_update=lock)
    _in_scope(doc)
    if not A.can(TYPE, "read", doc):
        from frappe.permissions import has_controller_permissions, has_user_permission

        user = frappe.session.user
        if (not has_controller_permissions(doc, "read", user=user)
                or not has_user_permission(_permission_view(doc, profile), user, ptype="read")):
            A.fail("当前账号无权访问此医务人员档案。", frappe.PermissionError)
    if right == "write" and not _can_edit(doc, _directory_profile("write")):
        A.fail("当前账号无权修改此医务人员档案。", frappe.PermissionError)
    return doc


def _employee(name, company):
    if not (A.can("Employee", "read") or A.can("Employee", "select")):
        A.fail("缺少人事档案选择权限。", frappe.PermissionError)
    doc = frappe.get_lazy_doc("Employee", A.text(name))
    if not frappe.has_permission("Employee", "select", doc=doc):
        A.fail("该人事档案不在可选范围。", frappe.PermissionError)
    row = frappe.db.get_value("Employee", name, ["name", "company", "status", "employee_number",
                                                "department", "designation", "user_id"], as_dict=True)
    if not row or row.company != company or row.status != "Active":
        A.fail("请选择同一机构的在职人事档案。")
    return row


def _hr_projection(doc):
    if not doc.get("employee") or not (A.can("Employee", "select") or A.can("Employee", "read")):
        return {}
    employee = frappe.get_lazy_doc("Employee", doc.employee)
    if not frappe.has_permission("Employee", "select", doc=employee):
        return {}
    # These are directory fields from the selected link. HR details are not read.
    allowed = _hr_fields()
    if not allowed:
        return {}
    row = frappe.db.get_value("Employee", doc.employee, allowed, as_dict=True)
    labels = {"department": "organization_department", "company": "employee_company"}
    return {labels.get(field, field): row.get(field) for field in allowed} if row else {}


def _hr_fields():
    fields = ("employee_number", "department", "designation", "company")
    if A.can("Employee", "read"):
        return A.fields("Employee", fields)
    if not A.can("Employee", "select"):
        return []
    meta = frappe.get_meta("Employee")
    masked = {field.fieldname for field in meta.get_masked_fields()}
    return [name for name in fields if meta.has_field(name) and not meta.get_field(name).permlevel and name not in masked]


def _rights(doc=None):
    return dict(can_create=A.can(TYPE, "create"), can_edit=bool(doc and _can_edit(doc, _directory_profile("write"))),
                read_fields=A.fields(TYPE, FIELDS), write_fields=A.fields(TYPE, (*EDIT, "status"), "write"),
                can_select_employee=A.can("Employee", "select") or A.can("Employee", "read"),
                can_select_user=A.can("User", "read"))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def listing(current=1, page_size=20, keyword="", employee_number="", company="", department="", kind="", status=""):
    A.require(TYPE, "read")
    readable = A.fields(TYPE, FIELDS)
    people = frappe.qb.DocType(TYPE)
    employees = frappe.qb.DocType("Employee")
    def hr_in(criterion):
        return people.employee.isin(frappe.qb.from_(employees).select(employees.name).where(criterion))
    filters = people.name.like(A.like(keyword))
    if keyword and "practitioner_name" in readable:
        filters |= people.practitioner_name.like(A.like(keyword))
    for field, value in ((COMPANY, company), ("department", department), (KIND, kind), ("status", status)):
        if not value:
            continue
        if field not in readable:
            A.fail("缺少人员筛选字段权限。", frappe.PermissionError)
        if field == COMPANY:
            A.checked("Company", value)
            filters &= (hr_in(employees.company == value) | (
                (people.employee.isnull() | (people.employee == "")) & (people[COMPANY] == value)))
        else:
            filters &= people[field] == A.text(value)
    filters &= directory_scope()
    can_search_code = "employee" in readable and "employee_number" in _hr_fields()
    if employee_number:
        if not can_search_code:
            A.fail("缺少人事档案选择权限。", frappe.PermissionError)
        visible = A.ReadQuery().get_query(table="Employee", fields=["name"], ignore_permissions=False,
            db_query_compat=True, filters={"employee_number": ["like", A.like(employee_number)]})
        filters &= people.employee.isin(visible)
    size = A.integer(page_size)
    profile = _directory_profile()
    rows = _directory_query(profile, fields=["name", "modified", *readable], filters=filters,
                            order_by="modified desc,name", limit=size, offset=(A.integer(current, 1, 1000000) - 1) * size)
    write_profile = _directory_profile("write") if profile else None
    for row in rows:
        row.update(_hr_projection(row))
        row["can_edit"] = _can_edit(frappe.get_lazy_doc(TYPE, row.name), write_profile)
    total = _directory_query(profile, fields=[{"COUNT": "name", "as": "total"}], filters=filters, order_by=None, limit=1)
    return A.no_store(dict(data=rows, total=total[0].total if total else 0, success=True, **_rights(),
                           can_search_code=can_search_code))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def detail(name):
    doc = _directory_doc(name)
    rights = _rights(doc)
    value = {key: doc.get(key) for key in ("name", "modified", *rights["read_fields"])}
    value.update(_hr_projection(frappe._dict(value)))
    return A.no_store(dict(doc=value, **rights))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def options(field, keyword="", company=""):
    A.require(TYPE, "read")
    if field not in LINKS or field not in A.fields(TYPE, [field]):
        A.fail("无权访问人员关联资料。", frappe.PermissionError)
    keyword = A.text(keyword, 120, empty=True)
    if field == "employee":
        from frappe.desk.search import search_link

        if not company:
            return A.no_store([])
        A.checked("Company", company)
        if not (A.can("Employee", "select") or A.can("Employee", "read")):
            return A.no_store([])
        rows = search_link("Employee", keyword, filters={"company": company, "status": "Active"},
                           reference_doctype=TYPE, link_fieldname="employee", page_length=30)
        return A.no_store([dict(value=r["value"], label=r.get("label") or r["value"]) for r in rows
                           if frappe.has_permission("Employee", "select", doc=r["value"])])
    if field == "department":
        from rehab.department_mapping import choices

        if company:
            A.checked("Company", company)
        allowed = _scope("Medical Department")
        return A.no_store([r for r in choices(company, keyword) if not allowed or r["value"] in allowed])
    source = LINKS[field]
    A.require(source, "read")
    label = "full_name" if source == "User" and A.fields(source, ["full_name"]) else "name"
    filters = {"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]} if source == "User" else {}
    rows = A.query(source, fields=list(dict.fromkeys(("name", label))), filters=filters,
                   or_filters={f: ["like", A.like(keyword)] for f in ("name", label)}, order_by="name", limit=30)
    return A.no_store([dict(value=r.name, label=r.get(label) or r.name) for r in rows
                       if source != "Company" or not _scope(source) or r.name in _scope(source)])


def _own_scope_profile():
    from frappe.core.doctype.user_permission.user_permission import get_user_permissions

    user = frappe.session.user
    rows = get_user_permissions(user).get(TYPE, [])
    if len(rows) != 1 or rows[0].applicable_for or rows[0].is_default or rows[0].hide_descendants:
        return None
    own_profile = rows[0].doc
    if not frappe.db.exists(TYPE, {"name": own_profile, "user_id": user}):
        return None
    if not frappe.db.exists("User Permission", {
        "user": user, "allow": TYPE, "for_value": own_profile, "apply_to_all_doctypes": 1,
    }):
        return None
    return own_profile


def _permission_view(doc, profile, owner=None):
    # This document is used for a native User Permission check only.
    return frappe.get_doc({**doc.as_dict(), "name": profile, "owner": owner or doc.owner})


def _delegated_write(doc, profile):
    from frappe.permissions import has_controller_permissions, has_permission

    if not profile or not A.can(TYPE, "write"):
        return False
    if not has_controller_permissions(doc, "write", user=frappe.session.user):
        return False
    return has_permission(TYPE, "write", doc=_permission_view(doc, profile),
                          ignore_share_permissions=True, print_logs=False)


def _can_edit(doc, profile):
    return A.can(TYPE, "write", doc) or _delegated_write(doc, profile)


def _scoped_registration(doc):
    """Allow an explicitly delegated insert when the actor has their own profile restriction."""
    from frappe.permissions import has_permission

    own_profile = _own_scope_profile()
    if not own_profile or not frappe.db.exists("DocType", REGISTRATION) or not A.can(REGISTRATION, "create"):
        return False
    # Evaluate the normal native create permission against the same proposed
    # values. Only the identity used in the self-rule check is substituted.
    # This object never reaches a save or changes the request's permission cache.
    permission_view = _permission_view(doc, own_profile, owner=frappe.session.user)
    return has_permission(TYPE, "create", doc=permission_view, ignore_share_permissions=True, print_logs=False)


def _save(doc):
    if doc.is_new():
        delegated = _scoped_registration(doc)
    else:
        delegated = not A.can(TYPE, "write", doc) and _delegated_write(doc, _directory_profile("write"))
    token = WRITING.set(True)
    try:
        doc.save(ignore_permissions=delegated)
    finally:
        WRITING.reset(token)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def save(data):
    data = A.payload(data, {"name", "modified", "values"})
    A.require(TYPE, "read")
    if data.get("name"):
        doc = _directory_doc(data["name"], "write", lock=True)
        A.version(doc, data.get("modified"))
    else:
        A.require(TYPE, "create")
        doc = frappe.new_doc(TYPE)
    values = A.payload(data.get("values"), A.fields(TYPE, EDIT, "write"))
    prior = {field: doc.get(field) or "" for field in EDIT}
    for field, value in values.items():
        value = A.text(value, empty=True)
        if field in ("employee", "user_id") and prior[field] and value != prior[field]:
            A.fail("已有人员绑定须通过身份纠错核验后调整。")
        doc.set(field, value)
    company = doc.get(COMPANY)
    if not (doc.first_name and company and doc.department and doc.get(KIND) in KINDS):
        A.fail("请填写姓名、人员类别、所属机构和医疗科室。")
    _in_scope(doc)
    A.checked("Company", company)
    A.checked("Medical Department", doc.department)
    if (company, doc.department) != (prior[COMPANY], prior["department"]):
        from rehab.department_mapping import assert_scope

        assert_scope(company, doc.department)
    if doc.employee and (doc.employee != prior["employee"] or company != prior[COMPANY] or doc.user_id != prior["user_id"]):
        frappe.db.get_value("Employee", doc.employee, "name", for_update=True)
        employee = _employee(doc.employee, company)
        if doc.user_id and employee.user_id and employee.user_id != doc.user_id:
            A.fail("人事档案与所选账号不一致。")
        if frappe.db.get_value(TYPE, {"employee": doc.employee, "name": ["!=", doc.name or ""]}, "name", for_update=True):
            A.fail("该人事档案已关联其他医务人员。")
        doc.designation = employee.designation
        doc.practitioner_type = "Internal"
    elif not doc.employee and doc.is_new():
        doc.practitioner_type = "External"
    if doc.user_id and doc.user_id != prior["user_id"]:
        A.checked("User", doc.user_id, lock=True)
        if doc.user_id == "Administrator" or not _identity_account(doc.user_id):
            A.fail("请选择启用的个人系统账号。")
        if frappe.db.get_value(TYPE, {"user_id": doc.user_id, "name": ["!=", doc.name or ""]}, "name", for_update=True):
            A.fail("该账号已关联其他医务人员。")
    if doc.employee and _owned_company(doc) != company:
        A.fail("服务机构必须与已关联人事档案的机构一致。")
    _save(doc)
    A.audit(doc, "维护医务人员档案")
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))


BUSINESS = (
    ("Rehab Staff Project Scope", "therapist", {}, "人员项目对照"),
    ("Rehab Staff Roster Slot", "therapist", {"enabled": 1, "ends_at": [">=", None]}, "未来班次"),
    ("Rehab Treatment Task", "assigned_to", {"status": ["in", ["Scheduled", "Accepted"]]}, "未完成治疗任务"),
)


def _relationships(doc):
    result = {}
    for dt, field, filters, title in BUSINESS:
        if not doc.user_id or not A.can(dt, "read") or not {field, *filters}.issubset(A.fields(dt, [field, *filters])):
            continue
        where = {**filters, field: doc.user_id}
        if company := _owned_company(doc):
            where["company"] = company
        if "ends_at" in where:
            where["ends_at"] = [">=", now_datetime()]
        rows = A.query(dt, fields=[{"COUNT": "name", "as": "total"}], filters=where, order_by=None, limit=1)
        result[title] = int(rows[0].total) if rows else 0
    team = "Rehab Therapy Team"
    if doc.user_id and A.can(team, "read") and "members" in A.fields(team, ["members"]):
        member_type = frappe.get_meta(team).get_field("members").options
        if "therapist" in A.fields(member_type, ["therapist"], parent=team):
            members = frappe.qb.DocType(member_type)
            teams = frappe.qb.DocType(team)
            filters = teams.name.isin(frappe.qb.from_(members).select(members.parent)
                .where((members.parenttype == team) & (members.therapist == doc.user_id)))
            if company := _owned_company(doc):
                filters &= teams.company == company
            rows = A.query(team, fields=[{"COUNT": "name", "as": "total"}], filters=filters, order_by=None, limit=1)
            result["治疗组"] = int(rows[0].total) if rows else 0
    return result


@frappe.whitelist(allow_guest=True, methods=["GET"])
def relationships(name):
    return A.no_store(_relationships(_directory_doc(name)))


@frappe.whitelist(allow_guest=True, methods=["GET"])
def preview_status(name):
    doc = _directory_doc(name, "write")
    if "status" not in A.fields(TYPE, ["status"], "write"):
        A.fail("缺少人员启停权限。", frappe.PermissionError)
    return A.no_store(dict(name=doc.name, status=doc.status, modified=str(doc.modified), counts=_relationships(doc)))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def set_status(data):
    data = A.payload(data, {"name", "modified", "status", "confirmed"})
    doc = _directory_doc(data.get("name"), "write", lock=True)
    A.version(doc, data.get("modified"))
    if "status" not in A.fields(TYPE, ["status"], "write"):
        A.fail("缺少人员启停权限。", frappe.PermissionError)
    if data.get("confirmed") is not True or data.get("status") not in ("Active", "Disabled"):
        A.fail("请确认医务人员启停操作。")
    if data["status"] == "Active" and doc.get(KIND):
        from rehab.department_mapping import assert_scope

        assert_scope(doc.get(COMPANY), doc.department)
    doc.status = data["status"]
    _save(doc)
    A.audit(doc, "启用医务人员" if doc.status == "Active" else "停用医务人员")
    return A.no_store(dict(name=doc.name, modified=str(doc.modified)))
