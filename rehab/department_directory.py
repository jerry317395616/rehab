"""Department workspace, projected strictly from native organization and staff grants."""

from collections import Counter, defaultdict
from datetime import date
import frappe
from frappe.utils import getdate
from rehab.console import console_departments as native, console_employees as hr
from rehab.console.navigation import require_staff
from rehab import charge_access as A, department_mapping as links, department_profiles as P
from rehab.medical_departments import enabled
from rehab import department_clinical as clinical, medical_departments as medical_api
from rehab.role_catalog import LEAD
from rehab.screening_api import atomic


def admin():
    return frappe.session.user == "Administrator" or "康复系统管理员" in A.roles()


def readable(dt, fields):
    return A.can(dt, "read") and set(fields).issubset(A.fields(dt, fields))


def allowed_staff():
    return (
        hr.can(hr.ACCESS)
        and (hr.can(hr.TYPE) or hr.can(hr.TYPE, "select"))
        and hr.can("Company")
        and {"department", "status", "company"}.issubset(
            hr.fields(["department", "status", "company"])
        )
    )


def can_link():
    return readable(links.TYPE, links.FIELDS) and A.can("Medical Department", "read")


def link_creation():
    return (
        can_link()
        and A.can(links.TYPE, "create")
        and {"department", "medical_department", "disabled"}.issubset(
            A.fields(links.TYPE, links.FIELDS, "write")
        )
    )


def _nodes():
    require_staff()
    root = native.root_name()
    return [n for n in native.get_tree()["nodes"] if n.name != root]


def _department(name, write=False, lock=False):
    native.access(require_read=True)
    dept = links.parent(name, write=write, lock=lock)
    return dept


def _coverage(nodes, profiles):
    # A designation never confers a role or a right. Narrow only the HR projection.
    if admin() or LEAD not in A.roles():
        return None, None
    emp = frappe.get_all(
        "Employee",
        filters=dict(user_id=frappe.session.user, status="Active"),
        fields=["name", "department", "company"],
        limit=2,
    )
    if len(emp) != 1:
        return set(), None
    own = emp[0]
    company = {r.name: r for r in nodes if r.get("company") == own.company}
    allowed = set()
    assigned = False
    for name, row in company.items():
        info = profiles.get(name, {})
        if row.get("disabled") or info.get("manager") != own.name:
            continue
        assigned = True
        mode = info.get("scope") or "本部门"
        if mode == "本机构":
            allowed.update(company)
        elif mode == "本部门及下级":
            branch = {name}
            while (
                extra := {r.name for r in company.values() if r.get("parent_department") in branch}
                - branch
            ):
                branch.update(extra)
            allowed.update(branch)
        elif mode == "指定部门":
            allowed.update(
                n for n in company if profiles.get(n, {}).get("code") in info.get("managed", [])
            )
        elif mode == "本部门":
            allowed.add(name)
    if not assigned and own.department in company:
        allowed.add(own.department)
    return allowed, own


def _employees(nodes, profiles, company="", department="", keyword="", limit=None):
    allowed, own = _coverage(nodes, profiles)
    emp = frappe.qb.DocType(hr.TYPE)
    filters = hr.scope() & (emp.status == "Active")
    if allowed is not None:
        if not own:
            return []
        restriction = emp.name == own.name
        if allowed:
            restriction |= emp.department.isin(sorted(allowed))
        filters &= restriction & (emp.company == own.company)
    if company:
        filters &= emp.company == company
    if department:
        filters &= emp.department == department
    fields = hr.fields(["employee_name", "company", "department", "designation", "employee_number"])
    if keyword:
        match = emp.name.like(A.like(keyword))
        if "employee_name" in fields:
            match |= emp.employee_name.like(A.like(keyword))
        filters &= match
    from frappe.query_builder.terms import NamedParameterWrapper
    from rehab.personnel_directory import _source

    params = NamedParameterWrapper()
    ids = hr.query(hr.TYPE, fields=["name"], filters=filters, order_by=None, limit=None)
    query = _source(hr.TYPE, ["modified", *fields], ["modified", *fields], ids, params)
    return frappe.db.sql(
        query + " ORDER BY name" + (" LIMIT 50" if limit else ""),
        params.get_parameters(),
        as_dict=True,
    )


def _relationships(names):
    result = defaultdict(list)
    if names:
        rows = A.query(
            links.TYPE,
            fields=["department", "medical_department"],
            filters={"disabled": 0, "department": ["in", list(names)]},
            limit=None,
            order_by="medical_department",
        )
        for row in rows:
            if enabled(row.medical_department):
                result[row.department].append(row.medical_department)
    return result


def _decorate(nodes):
    names = [row.name for row in nodes if row.get("company")]
    profiles = P.profiles(names)
    staff = allowed_staff()
    people = _employees(nodes, profiles) if staff else []
    managers = {p.name: p for p in people}
    counts = Counter((p.company, p.department) for p in people)
    allowed, own = _coverage(nodes, profiles) if staff else (set(), None)
    mappings = _relationships(names) if can_link() else None
    is_admin = admin()
    ids = {p["code"]: name for name, p in profiles.items()}
    for node in nodes:
        if not node.get("company"):
            continue
        profile = profiles.get(node.name, {}).copy()
        managed = profile.pop("managed", [])
        if is_admin:
            profile.update(managed=[ids[c] for c in managed if c in ids])
        else:
            profile.pop("scope", None)
        manager = profile.pop("manager", None)
        person = managers.get(manager)
        visible = allowed is None or node.name in allowed or (own and node.name == own.department)
        issues = []
        if staff and visible:
            profile["direct"] = counts[node.company, node.name]
            if person and person.company == node.company:
                profile.update(manager=manager, manager_name=person.get("employee_name") or manager)
            elif manager:
                profile["manager_hidden"] = True
                issues.append("负责人待核实")
            else:
                issues.append("未设负责人")
        default = profile.pop("default_medical", None)
        if mappings is not None:
            active = mappings[node.name]
            profile["medical"] = active
            if default and default in active:
                profile["default_medical"] = default
            elif default and not active:
                issues.append("默认科室不可用")
            elif len(active) > 1:
                issues.append("待选默认科室")
            if profile.get("category") in ("临床", "康复治疗", "医技") and not active:
                issues.append("未关联医疗科室")
        if not profile.get("category"):
            issues.append("未分类")
        if not is_admin:
            profile.pop("notes", None)
        node["profile"] = dict(**profile, issues=[] if node.get("disabled") else issues)
    return dict(
        staff=staff,
        can_manage_scope=is_admin,
        can_map=link_creation(),
        today=str(getdate()),
        can_create_medical=(
            link_creation()
            and A.can(links.TYPE, "write")
            and A.can("Medical Department", "create")
            and "department" in A.fields("Medical Department", ["department"], "write")
        ),
        can_default=mappings is not None and A.can(links.TYPE, "write"),
        can_read_map=mappings is not None,
    )


@frappe.whitelist(methods=["GET"])
def directory():
    nodes = _nodes()
    caps = _decorate(nodes)
    return A.no_store(dict(nodes=nodes, **caps))


@frappe.whitelist(methods=["GET"])
def staff_options(company, keyword=""):
    native.access(require_read=True)
    A.checked("Company", company)
    if not allowed_staff():
        A.fail("缺少人员目录权限。", frappe.PermissionError)
    nodes = _nodes()
    people = _employees(
        nodes, P.profiles([r.name for r in nodes]), company=company, keyword=keyword, limit=50
    )
    return A.no_store(
        [
            dict(
                value=p.name,
                label=(p.get("employee_name") or p.name) + " · " + p.name,
                department=p.department,
                modified=str(p.modified),
            )
            for p in people
        ]
    )


@frappe.whitelist(methods=["GET"])
def medical_choices(company, keyword=""):
    opts = native.get_options()
    if not opts["can_create"] or not link_creation():
        A.fail("缺少新增科室关联的权限。", frappe.PermissionError)
    A.checked("Company", company)
    return A.no_store(
        dict(
            options=links.choices(company, keyword, scoped=False),
            first=not links.configured(company),
        )
    )


def _session_count(company, medical):
    """Count visible sessions once, including verifiable legacy rows without a department."""
    def scoped(doctype, fields, **filters):
        return A.ReadQuery().get_query(
            table=doctype, fields=fields, filters=filters, ignore_permissions=False,
            db_query_compat=True, order_by=None,
        )

    session, task, order = map(
        frappe.qb.DocType, ("Therapy Session", "Rehab Treatment Task", "Rehab Order")
    )
    today = getdate()
    query = scoped(
        "Therapy Session", [{"COUNT": "name", "as": "total"}],
        company=company, docstatus=1,
        start_date=["between", [frappe.utils.add_days(today, -29), today]],
    )
    matches = session.department.isin(medical)
    context = {"company", "patient", "therapy_type"}
    if (
        readable("Therapy Session", context | {"rehab_order", "rehab_treatment_task"})
        and readable("Rehab Treatment Task", context | {"status", "department", "rehab_order", "therapy_session"})
        and readable("Rehab Order", context | {"clinical_department"})
    ):
        # Require reciprocal links and both visible sources. Never reassign a populated
        # department, infer it from a staff profile, or edit a submitted document.
        orders = scoped("Rehab Order", ["name"], company=company).where(
            (order.clinical_department == task.department)
            & (order.patient == task.patient)
            & (order.therapy_type == task.therapy_type)
        )
        tasks = scoped(
            "Rehab Treatment Task", ["name"], company=company,
            status="Completed", department=["in", medical],
        ).where(
            (task.therapy_session == session.name)
            & (task.rehab_order == session.rehab_order)
            & (task.patient == session.patient)
            & (task.therapy_type == session.therapy_type)
            & task.rehab_order.isin(orders)
        )
        missing = session.department.isnull() | (session.department == "")
        matches |= missing & session.rehab_treatment_task.isin(tasks)
    rows = query.where(matches).run(as_dict=True)
    return int(rows[0].total) if rows else 0


def _workload(dept, medical):
    # Totals are for the visible linked clinical departments, never patient-level data.
    result = clinical.workload(dept.company, medical)
    if medical and readable("Therapy Session", {"company", "department", "start_date"}):
        result["sessions"] = _session_count(dept.company, medical)
    return result


@frappe.whitelist(methods=["GET"])
def detail(department):
    context = native.get_department(department)
    name = context["department"]["name"]
    if context["is_root"] or not context["department"].get("company"):
        return context
    dept = _department(name)
    nodes = _nodes()
    caps = _decorate(nodes)
    profile = next(n["profile"] for n in nodes if n.name == name)
    if not admin():
        profile.pop("notes", None)
    workload = _workload(dept, profile.get("medical"))
    return A.no_store(dict(**context, **caps, profile=profile, workload=workload))


@frappe.whitelist(methods=["GET"])
def members(department):
    from rehab.personnel_directory import _rights

    dept = _department(department)
    if not allowed_staff():
        A.fail("缺少人员目录权限。", frappe.PermissionError)
    nodes = _nodes()
    profiles = P.profiles([r.name for r in nodes])
    people = _employees(nodes, profiles, dept.company, dept.name)
    allowed, _ = _coverage(nodes, profiles)
    can_transfer = bool(
        hr.can(hr.ACCESS, "write")
        and "department" in hr.fields(hr.EDIT, write=True)
        and A.can("Department", "write", dept)
        and (allowed is None or dept.name in allowed)
    )
    return A.no_store(dict(data=people, rights=_rights(), can_transfer=can_transfer))


@frappe.whitelist(methods=["GET"])
def history(department, current=1):
    dept = _department(department)
    code = P.profiles([dept.name]).get(dept.name, {}).get("code")
    if not code:
        return A.no_store(dict(data=[], total=0, success=True))
    filters = {"department_code": code}
    fields = ["name", "creation", "action_label", "summary"]
    if admin():
        fields.append("owner")
    rows = frappe.get_all(
        P.CHANGE,
        fields=fields,
        filters=filters,
        order_by="creation desc",
        limit=10,
        start=(A.integer(current, 1, 100000) - 1) * 10,
    )
    return A.no_store(dict(data=rows, total=frappe.db.count(P.CHANGE, filters), success=True))


@frappe.whitelist(methods=["POST"])
def page_flags(data):
    names = A.payload(data, {"names"}).get("names")
    if not isinstance(names, list) or len(names) > 100:
        A.fail("请按页读取部门。")
    permissions, _ = native.access(require_read=True)
    rows = (
        native.query(
            fields=["name", "modified"],
            filters={"name": ["in", [A.text(n) for n in names]]},
            limit=100,
        )
        if names
        else []
    )
    for row in rows:
        row.update(native.flags(frappe.get_lazy_doc("Department", row.name), permissions))
    return A.no_store(rows)


def _validated(dept, profile):
    data = A.payload(profile, set(P.LABELS))
    if not data:
        return {}
    if not dept.company or not dept.parent_department:
        A.fail("仅支持机构下属部门。")
    is_admin = admin()
    fields = set(data)
    if not is_admin and fields & {"scope", "managed", "notes"}:
        A.fail("仅康复系统管理员可维护人员查看范围及内部说明。", frappe.PermissionError)
    result = {}
    for key, maximum in dict(
        short_name=40,
        category=12,
        scope=16,
        phone=40,
        office=140,
        notes=500,
        manager=140,
        default_medical=140,
    ).items():
        if key in data:
            value = data[key]
            if key == "notes" and isinstance(value, str):
                value = value.replace("\r", "").replace("\n", " ")
            result[key] = A.text(value, maximum, empty=True)
    if result.get("category") and result["category"] not in P.CATEGORIES:
        A.fail("部门分类无效。")
    if "established" in data:
        day = data["established"]
        try:
            result["established"] = date.fromisoformat(day).isoformat() if day else ""
        except ValueError, TypeError:
            A.fail("成立日期格式无效。")
    if "sort_order" in data:
        result["sort_order"] = A.integer(data["sort_order"] or 0, 0, 99999)
    prior = P.profiles([dept.name]).get(dept.name, {})
    if "manager" in result and result["manager"] != (prior.get("manager") or ""):
        if not is_admin or not allowed_staff():
            A.fail("需要康复系统管理员及人员目录权限才能调整负责人。", frappe.PermissionError)
        if result["manager"]:
            person = hr._checked(result["manager"], lock=True)
            if person.company != dept.company or person.status != "Active":
                A.fail("负责人必须是本机构在职员工。")
    if "default_medical" in result:
        if not can_link() or not A.can(links.TYPE, "write"):
            A.fail("缺少医疗科室关联维护权限。", frappe.PermissionError)
        default = result["default_medical"]
        if default and (dept.disabled or default not in _relationships([dept.name])[dept.name]):
            A.fail("请选择已启用且已关联的医疗科室。")
    if "manager" in result and result["manager"] != prior.get("manager") and "scope" not in data:
        # A new person never inherits a predecessor's explicit scope by accident.
        result.update(scope="本部门", managed=[])
    if "scope" in data or "managed" in data:
        if not allowed_staff():
            A.fail("需要人员目录权限才能配置人员范围。", frappe.PermissionError)
        scope = result.get("scope") or "本部门"
        if scope not in P.SCOPES:
            A.fail("人员查看范围无效。")
        chosen = data.get("managed") or []
        if not isinstance(chosen, list) or len(chosen) > 100:
            A.fail("最多指定 100 个部门。")
        result.update(scope=scope, managed=[])
        if scope == "指定部门":
            if not chosen:
                A.fail("请选择负责人可查看的部门。")
            for n in chosen:
                other = _department(n, lock=True)
                if other.disabled or other.company != dept.company:
                    A.fail("只能指定同机构启用部门。")
                code = P.profiles([other.name]).get(other.name, {}).get("code")
                if not code:
                    A.fail("指定部门编码尚未就绪，请刷新后重试。")
                result["managed"].append(code)
    return result


@frappe.whitelist(methods=["POST"])
@atomic
def create(data):
    data = A.payload(data, {"values", "profile", "medical", "first_confirmed", "new_medical"})
    medical = data.get("medical") or []
    create_medical = data.get("new_medical", False)
    if not isinstance(create_medical, bool) or (create_medical and medical):
        A.fail("请在新建同名医疗科室与关联已有科室中选择一种方式。")
    if (medical or create_medical) and not link_creation():
        A.fail("缺少新增科室关联权限。", frappe.PermissionError)
    if not isinstance(medical, list) or len(medical) > 50:
        A.fail("一次最多关联 50 个医疗科室。")
    created = native.create_department({"values": data.get("values")})
    if create_medical or medical or data.get("profile"):
        dept = _department(created["name"], write=True, lock=True)
        links.lock_company(dept.company)
        if (
            (medical or create_medical)
            and not links.configured(dept.company, lock=True)
            and data.get("first_confirmed") is not True
        ):
            A.fail("首条关联会将本机构可选科室限制为启用的关联，请先核对影响。")
        if create_medical:
            A.require("Medical Department", "create")
            if "department_name" not in A.fields("Department", ["department_name"]):
                A.fail("缺少部门名称读取权限。", frappe.PermissionError)
            label = A.text(dept.department_name)
            if frappe.db.exists("Medical Department", label):
                A.fail("同名医疗科室已存在，请选择关联已有科室，或核对其启用状态及权限。")
            medical = [medical_api.save_entry(dict(values=dict(department=label)))["name"]]
        for m in medical:
            links.save_mapping(dict(department=dept.name, medical_department=A.text(m), disabled=0))
        updates = _validated(dept, data.get("profile", {}))
        if len(medical) == 1 and (create_medical or A.can(links.TYPE, "write")):
            updates.update(_validated(dept, {"default_medical": medical[0]}))
        P.write(dept.name, updates)
    return created


def _impact(doc):
    links.lock_company(doc.company)
    people = None
    if allowed_staff():
        nodes = _nodes()
        people = len(_employees(nodes, P.profiles([n.name for n in nodes]), doc.company, doc.name))
    active = _relationships([doc.name])[doc.name] if can_link() else None
    children = native.query(fields=["name"], filters=dict(parent_department=doc.name), limit=None)
    info = P.profiles([doc.name]).get(doc.name, {})
    return dict(
        children=len(children),
        staff=people,
        manager=bool(info.get("manager")) if people is not None else None,
        mappings=len(active) if active is not None else None,
        has_default=bool(info.get("default_medical")) if active is not None else None,
        **_workload(doc, active),
    )


@frappe.whitelist(methods=["POST"])
def preview(data):
    data = A.payload(data, {"department", "modified", "values", "profile"})
    core = {k: v for k, v in data.items() if k != "profile"}
    doc, values, reasons = native.preview_data(core)
    if data.get("profile"):
        links.lock_company(doc.company)
        _validated(doc, data["profile"])
    result = native.preview_change(core)
    if reasons:
        result["impact"] = _impact(doc)
        if values.get("disabled") and not doc.disabled:
            result["blocked"] = P.disable_blocks(doc.name)
            result["reasons"] = [
                reason.replace(
                    "停用当前部门；下级部门的状态分别管理。",
                    "停用前须处理在职人员、启用的下级部门和科室关联。",
                )
                for reason in reasons
            ]
        frappe.cache.set_value(
            "rehab:department-impact:" + result["token"], result["impact"], expires_in_sec=300
        )
    return result


@frappe.whitelist(methods=["POST"])
@atomic
def save(data):
    data = A.payload(data, {"department", "modified", "values", "token", "profile"})
    core = {k: v for k, v in data.items() if k != "profile"}
    doc, _, reasons = native.preview_data(core)
    links.lock_company(doc.company)
    if reasons:
        native.token_key(data.get("token"))
        if frappe.cache.get_value(
            "rehab:department-impact:" + data["token"], use_local_cache=False
        ) != _impact(doc):
            A.fail("影响范围已变化，请重新核对。", frappe.TimestampMismatchError)
    updates = _validated(doc, data.get("profile", {}))
    saved = native.save_department(core)
    if updates:
        P.write(doc.name, updates)
    return saved


@frappe.whitelist(methods=["POST"])
@atomic
def transfer(data):
    data = A.payload(data, {"employee", "modified", "source", "destination", "reason"})
    reason = A.text(data.get("reason"), 140)
    hr.access("write")
    if not allowed_staff():
        A.fail("缺少人员目录权限。", frappe.PermissionError)
    native.lock_tree()
    target = _department(data.get("destination"), write=True, lock=True)
    source = _department(data.get("source"), write=True, lock=True)
    if source.company != target.company or target.disabled or target.name == source.name:
        A.fail("调入部门须为同机构的其他启用部门。")
    nodes = _nodes()
    profiles = P.profiles([r.name for r in nodes])
    allowed, _ = _coverage(nodes, profiles)
    if allowed is not None and not {source.name, target.name}.issubset(allowed):
        A.fail("调出或调入部门超出管理范围。", frappe.PermissionError)
    employee = hr._checked(data.get("employee"), lock=True)
    A.version(employee, data.get("modified"))
    if (
        employee.status != "Active"
        or employee.company != target.company
        or employee.department != source.name
    ):
        A.fail("员工任职信息已变化，请刷新后重试。")
    if profiles.get(source.name, {}).get("manager") == employee.name:
        A.fail("该员工是调出部门负责人，请先交接负责人。")
    hr.save(
        dict(
            name=employee.name, modified=str(employee.modified), values={"department": target.name}
        )
    )
    A.audit(employee, "部门调动", reason)
    for name, action in [(source.name, "人员调出"), (target.name, "人员调入")]:
        P.record(P.ensure(name), action, "已调整一名在职人员的组织归属，详情见员工档案。")
    return A.no_store(dict(success=True))


@frappe.whitelist(methods=["POST"])
@atomic
def bulk(data):
    data = A.payload(data, {"company", "rows", "confirm"})
    permissions, _ = native.access()
    if not permissions["can_create"] or not admin():
        A.fail("缺少部门批量新增权限。", frappe.PermissionError)
    company = A.checked("Company", data.get("company")).name
    rows = data.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        A.fail("每批请提交 1 至 100 个新部门。")
    native.lock_tree()
    seen = set()
    prepared = []
    for i, item in enumerate(rows, 1):
        line = A.payload(
            item, {"department_name", "parent_department", "is_group", "category", "short_name"}
        )
        label = A.text(line.get("department_name"))
        if label.casefold() in seen or frappe.db.exists(
            "Department", {"company": company, "department_name": label}
        ):
            A.fail(f"第 {i} 行重复，请检查本机构现有部门及导入内容。")
        seen.add(label.casefold())
        values = dict(
            company=company,
            department_name=label,
            parent_department=line.get("parent_department") or None,
            is_group=A.switch(line.get("is_group", 0)),
        )
        native.values_of(values, permissions)
        profile = dict(
            category=A.text(line.get("category"), 12, empty=True),
            short_name=A.text(line.get("short_name"), 40, empty=True),
        )
        if profile["category"] and profile["category"] not in P.CATEGORIES:
            A.fail(f"第 {i} 行部门分类无效。")
        prepared.append(dict(values=values, profile=profile))
    if data.get("confirm") is True:
        for row in prepared:
            create(row)
    return A.no_store(dict(count=len(prepared)))
