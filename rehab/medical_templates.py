"""Scoped and versioned text templates for patient documents."""

from contextvars import ContextVar

import frappe
from frappe.model.document import Document
from frappe.utils import cint, now_datetime, nowdate

from rehab.admin_policy import identifier
from rehab.assessment_api import _query_for, _visible_link
from rehab.assessment_rules import digest, validate_note
from rehab.care_catalog import check_version, rule
from rehab.care_rules import parse_object
from rehab.function_access import business_whitelist, company_function, business_functions
from rehab.medical_template_format import (
    PLACEHOLDERS, SAMPLE, TOKEN, FIELD_GROUPS, TABLE_FIELDS, CHART_ONLY,
    render_html, render_text, check_fields, plain_html, chart_values, validated_html,
)
from rehab.permissions import is_manager
from rehab.scheduling_writes import atomic_task_action, controlled_write
from rehab.system_admin_bootstrap import ROLE as SYSTEM_ADMIN_ROLE

TEMPLATE = "Rehab Medical Template"
CATEGORY = "Rehab Medical Template Category"
SCOPES = ("Personal", "Department", "Institution")
KINDS = ("Chart", "Communication", "Plan", "Consent", "Treatment")
TEXT_LIMITS = {"Chart": 10000, "Communication": 10000, "Plan": 10000, "Consent": 4000, "Treatment": 4000}
KIND_SQL = "COALESCE(NULLIF(document_kind,''),'Communication')"
STATES = ("Draft", "In Review", "Rejected", "Published", "Superseded", "Withdrawn", "Discarded")
AUTHORS = {"Rehab Physician", "Rehab Therapist", "Rehab Nurse", "Rehab Clinical Reviewer"}
HEADERS = ("name", "template_title", "company", "category", "document_kind", "scope", "department", "status",
           "authored_by", "revision", "modified", "reviewed_by", "reviewed_at", "review_note")
_writing = ContextVar("rehab_medical_template_write", default=None)


def deny():
    frappe.throw("当前岗位或机构科室范围不允许此模板操作。", frappe.PermissionError)


def catalog_admin():
    return is_manager() or SYSTEM_ADMIN_ROLE in frappe.get_roles()


def can_access():
    return bool(catalog_admin() or AUTHORS.intersection(frappe.get_roles()))


def access():
    if frappe.session.user == "Guest" or not can_access():
        deny()


def reviewer(company=None):
    return (is_manager() or "Rehab Clinical Reviewer" in business_functions()
            or bool(company and company_function("Rehab Clinical Reviewer", company)))


def review_companies():
    if reviewer():
        return None
    grants = frappe.get_all("Rehab Individual Authorization", filters={
        "account": frappe.session.user, "function_key": "Rehab Clinical Reviewer", "enabled": 1,
    }, pluck="grant_company")
    return sorted({c for c in grants if c and reviewer(c) and _visible_link("Company", c)})


def preference_key():
    return digest([frappe.local.site, frappe.session.user])


class Protected(Document):
    def validate(self):
        if _writing.get() != self.doctype or self.docstatus:
            deny()

    def on_trash(self, *args, **kwargs):
        frappe.throw("模板和分类须保留历史，请使用作废或停用。", frappe.PermissionError)

    before_rename = on_trash
    before_discard = on_trash


class MedicalTemplate(Protected):
    pass


class MedicalTemplateCategory(Protected):
    pass


def persist(doc):
    token = _writing.set(doc.doctype)
    try:
        return doc.save(ignore_permissions=True)
    finally:
        _writing.reset(token)


def text(value, label, maximum, required=True):
    return rule(validate_note, value or "", label, required=required, maximum=maximum)


def document_kind(value=None):
    kind = value or "Communication"
    if kind not in KINDS:
        frappe.throw("文书用途无效。")
    return kind


def verify_body(value, kind):
    body = text(value, "模板正文", min(8000, TEXT_LIMITS[kind]))
    rule(check_fields, body, kind)
    return body


def check_org(company, department=None):
    if not _visible_link("Company", company) or department and not _visible_link("Medical Department", department):
        deny()


def category(name, company, active=False, lock=False):
    doc = frappe.get_doc(CATEGORY, rule(identifier, name, "文档分类"), for_update=lock)
    if doc.company != company:
        deny()
    if active and (not doc.enabled or doc.parent_category and
                   not frappe.db.get_value(CATEGORY, doc.parent_category, "enabled", for_update=lock)):
        frappe.throw("请选择仍然启用的文档分类。")
    return doc


def read(name, lock=False):
    access()
    doc = frappe.get_doc(TEMPLATE, rule(identifier, name, "病历模板"), for_update=lock)
    check_org(doc.company, doc.department)
    own = doc.authored_by == frappe.session.user
    if doc.scope == "Personal" and not own:
        deny()
    reviewed = doc.status == "Rejected" and doc.reviewed_by == frappe.session.user and reviewer(doc.company)
    if doc.scope in ("Department", "Institution") and doc.status in ("Draft", "Rejected", "Discarded") and not (own or reviewed):
        deny()
    if doc.status == "In Review" and not (own or reviewer(doc.company)):
        deny()
    return doc


def category_rows(company=None):
    companies = frappe.get_list("Company", pluck="name", limit_page_length=0)
    if not companies:
        return []
    if company:
        check_org(company)
    return frappe.get_all(CATEGORY, filters={"company": company or ["in", companies]},
        fields=["name", "category_title", "parent_category", "company", "enabled", "modified"],
        order_by="category_title asc,name asc", limit_page_length=0)


@business_whitelist(methods=["GET"])
def options(company=None):
    access()
    return dict(companies=frappe.get_list("Company", fields=["name as label", "name as value"], limit_page_length=0),
        departments=frappe.get_list("Medical Department", fields=["name as label", "name as value"], limit_page_length=0),
        categories=category_rows(company), placeholders=PLACEHOLDERS, can_manage_categories=catalog_admin(),
        can_review=bool(reviewer() or review_companies()), field_groups=FIELD_GROUPS,
        chart_only=sorted(CHART_ONLY), preference_key=preference_key(), sample=SAMPLE,
        writer_ready="suite" in frappe.get_installed_apps())


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def save_category(values, name=None, expected=None):
    access()
    if not catalog_admin():
        deny()
    values = rule(parse_object, values, "文档分类")
    company = rule(identifier, values.get("company"), "机构")
    check_org(company)
    title = text(values.get("category_title"), "分类名称", 140)
    parent_name = values.get("parent_category") or None
    enabled = cint(values.get("enabled", 1))
    if str(values.get("enabled", 1)) not in ("0", "1") or parent_name and parent_name == name:
        frappe.throw("分类状态或上级分类无效。")
    frappe.db.sql("SELECT name FROM tabCompany WHERE name=%s FOR UPDATE NOWAIT", (company,))
    parent = category(parent_name, company, active=bool(enabled), lock=True) if parent_name else None
    if parent and parent.parent_category:
        frappe.throw("文档分类最多两级。")
    if name:
        doc = category(name, company, lock=True)
        check_version(doc, expected)
        if (doc.parent_category or None) != parent_name:
            frappe.throw("已有分类保留原层级，请新建分类用于新的模板。")
        if not enabled and frappe.db.exists(CATEGORY, {"parent_category": doc.name, "enabled": 1}):
            frappe.throw("请先停用仍启用的二级分类。")
    else:
        doc = frappe.get_doc(dict(doctype=CATEGORY, company=company, parent_category=parent_name))
    key = digest([company, parent_name, title.casefold()])
    if frappe.db.exists(CATEGORY, {"category_key": key, "name": ["!=", doc.name or ""]}):
        frappe.throw("同一层级已有同名分类。")
    doc.update(dict(category_title=title, category_key=key, enabled=enabled))
    persist(doc)
    return dict(name=doc.name, modified=str(doc.modified))


def visible_filters(company=None, scope=None, status=None, search=None, category_name=None, kind=None, view=None):
    user = frappe.session.user
    actor = frappe.db.escape(user).replace("%", "%%")
    company_scope = _query_for("Company", user).replace("%", "%%")
    department_scope = _query_for("Medical Department", user).replace("%", "%%")
    companies = review_companies()
    review_scope = "1=1" if companies is None else "0=1"
    if companies:
        review_scope = "company IN (" + ",".join(frappe.db.escape(c).replace("%", "%%") for c in companies) + ")"
    reviewed = f"OR (({review_scope}) AND (status='In Review' OR (status='Rejected' AND reviewed_by={actor})))"
    clauses = [f"company IN ({company_scope})",
        f"""((scope='Personal' AND authored_by={actor}) OR
          ((scope='Institution' OR (scope='Department' AND department IN ({department_scope})))
          AND (authored_by={actor} OR status IN ('Published','Superseded','Withdrawn') {reviewed})))"""]
    params = []
    if view == "mine":
        clauses.append(f"authored_by={actor}")
    elif view == "review":
        clauses.append(f"status='In Review' AND authored_by!={actor} AND ({review_scope})")
    elif view not in (None, "", "all"):
        frappe.throw("模板视图无效。")
    if company:
        check_org(company)
    for column, value, allowed in (("company", company, None), ("scope", scope, SCOPES), ("status", status, STATES)):
        if value:
            if allowed and value not in allowed:
                frappe.throw("病历模板筛选值无效。")
            clauses.append(f"{column}=%s")
            params.append(value)
    if not status:
        clauses.append("status!='Discarded'")
    if kind:
        clauses.append(KIND_SQL + "=%s")
        params.append(document_kind(kind))
    if category_name:
        row = frappe.get_doc(CATEGORY, rule(identifier, category_name, "文档分类"))
        check_org(row.company)
        clauses.append(f"(category=%s OR category IN (SELECT name FROM `tab{CATEGORY}` WHERE parent_category=%s))")
        params.extend([row.name, row.name])
    if search:
        clauses.append("template_title LIKE %s")
        params.append("%" + text(search, "模板名称", 100).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    return " AND ".join(clauses), params


@business_whitelist(methods=["GET"])
def directory(company=None, category_name=None, scope=None, status=None, search=None, page=1, page_size=20, document_kind=None, view=None):
    access()
    where, params = visible_filters(company, scope, status, search, category_name, document_kind, view)
    base, args = visible_filters(company, scope, status, search, None, document_kind, view) if category_name else (where, params)
    counts = dict(frappe.db.sql(f"SELECT category,COUNT(*) FROM `tab{TEMPLATE}` WHERE {base} GROUP BY category", tuple(args)))
    size = max(1, min(cint(page_size) or 20, 100))
    rows = frappe.db.sql(f"SELECT {','.join(HEADERS)} FROM `tab{TEMPLATE}` WHERE {where} "
        "ORDER BY modified DESC,name DESC LIMIT %s OFFSET %s", (*params, size, (max(1, cint(page))-1)*size), as_dict=True)
    total = frappe.db.sql(f"SELECT COUNT(*) FROM `tab{TEMPLATE}` WHERE {where}", tuple(params))[0][0]
    for row in rows:
        row.document_kind = row.document_kind or "Communication"
    return dict(rows=rows, total=total, category_counts=counts)


def family(doc, lock=False):
    return frappe.db.sql(f"SELECT name,revision,status FROM `tab{TEMPLATE}` WHERE family_key=%s ORDER BY revision"
        + (" FOR UPDATE NOWAIT" if lock else ""), (doc.family_key,), as_dict=True)


@business_whitelist(methods=["GET"])
def detail(name):
    doc = read(name)
    own = doc.authored_by == frappe.session.user
    out = {key: doc.get(key) for key in (*HEADERS, "body", "rich_body", "copied_from", "previous_template")}
    out["document_kind"] = document_kind(doc.document_kind)
    out.update(
        reviewed_by_name=frappe.db.get_value("User", doc.reviewed_by, "full_name") if doc.reviewed_by else None,
        history=[row for row in family(doc) if own or row.name == doc.name or row.status in ("Published", "Superseded", "Withdrawn")
                 or row.status == "In Review" and reviewer(doc.company)],
        can_edit=own and doc.status in ("Draft", "Rejected"),
        can_review=not own and reviewer(doc.company) and doc.status == "In Review",
        can_withdraw=doc.status == "Published" and (own or doc.scope in ("Department", "Institution") and reviewer(doc.company)),
        can_recall=own and doc.status == "In Review" and (doc.scope == "Department" or catalog_admin()),
        can_revise=own and doc.status in ("Published", "Superseded", "Withdrawn"),
    )
    if out.get("previous_template") and not any(
        r.name == out["previous_template"] for r in out["history"]
    ):
        # A recalled draft remains private to its author. Review against the last visible version.
        out["previous_template"] = next((r.name for r in reversed(out["history"]) if r.revision < doc.revision), None)
    return out


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def save(values, name=None, expected=None, copied_from=None, writer="0"):
    access()
    values = rule(parse_object, values, "病历模板")
    kind = document_kind(values.get("document_kind"))
    company = rule(identifier, values.get("company"), "机构")
    scope = values.get("scope")
    if scope == "Institution" and not catalog_admin():
        deny()
    if scope not in SCOPES:
        frappe.throw("模板适用范围无效。")
    department = rule(identifier, values.get("department"), "科室") if scope == "Department" else None
    check_org(company, department)
    target_category = category(values.get("category"), company, active=True, lock=True)
    if name:
        doc = read(name, lock=True)
        check_version(doc, expected)
        if doc.authored_by != frappe.session.user or doc.status not in ("Draft", "Rejected"):
            deny()
        if (doc.company, doc.scope, doc.department or None) != (company, scope, department):
            frappe.throw("原机构和适用范围保留，请复制为独立模板以变更范围。")
        if document_kind(doc.document_kind) != kind:
            frappe.throw("原文书用途保留，请复制为独立模板以变更用途。")
    else:
        original = read(copied_from) if copied_from else None
        if original and original.company != company:
            deny()
        doc = frappe.get_doc(dict(doctype=TEMPLATE, company=company, scope=scope, department=department,
            authored_by=frappe.session.user, family_key=frappe.generate_hash(length=24), revision=1,
            copied_from=original.name if original else None))
    allow_empty = str(writer) == "1" and "suite" in frappe.get_installed_apps()
    submitted_body = values.get("body")
    body = (doc.body or "") if allow_empty and submitted_body is None else verify_body(submitted_body, kind)
    if body != (doc.body or ""):
        doc.rich_body = original.get("rich_body") if not name and original and original.body == body else None
        doc.writer_file = None
    doc.update(dict(template_title=text(values.get("template_title"), "模板名称", 140), document_kind=kind,
                    category=target_category.name, body=body, status="Draft"))
    persist(doc)
    return detail(doc.name)


@business_whitelist(methods=["POST"])
@atomic_task_action
@controlled_write
def transition(name, expected, action, note=None):
    doc = read(name)
    rows = family(doc, lock=True)
    doc = read(name, lock=True)
    check_version(doc, expected)
    own = doc.authored_by == frappe.session.user
    if doc.scope == "Institution" and action in ("revise", "submit", "recall") and not catalog_admin():
        deny()
    if action == "recall":
        if not own or doc.status != "In Review" or doc.scope not in ("Institution", "Department") or rows[-1].name != doc.name:
            deny()
        # Retain the exact submitted body and Writer file, never reuse the revision or its review stamp.
        doc.status = "Discarded"
        persist(doc)
    if action == "recall" or (action == "revise" and own and doc.status in ("Published", "Superseded", "Withdrawn")):
        if action != "recall" and rows[-1].status in ("Draft", "In Review", "Rejected"):
            frappe.throw("本系列已有未办结版本，请先处理该版本。")
        newer = frappe.get_doc(dict(doctype=TEMPLATE, **{key: doc.get(key) for key in
            ("template_title", "company", "category", "scope", "department", "authored_by", "body", "rich_body", "family_key")}))
        newer.update(dict(status="Draft", document_kind=document_kind(doc.document_kind),
                          previous_template=rows[-1].name, revision=rows[-1].revision+1))
        persist(newer)
        return detail(newer.name)
    if action == "submit" and own and doc.scope in ("Department", "Institution") and doc.status in ("Draft", "Rejected"):
        state = "In Review"
    elif action in ("approve", "reject") and not own and reviewer(doc.company) and doc.status == "In Review":
        state = "Published" if action == "approve" else "Rejected"
        doc.update(dict(reviewed_by=frappe.session.user, reviewed_at=now_datetime(),
                        review_note=text(note, "审核意见", 2000)))
    elif action == "publish" and own and doc.scope == "Personal" and doc.status == "Draft":
        state = "Published"
    elif action == "discard" and own and doc.status in ("Draft", "Rejected"):
        state = "Discarded"
    elif action == "withdraw" and doc.status == "Published" and (own or doc.scope in ("Department", "Institution") and reviewer(doc.company)):
        state = "Withdrawn"
    else:
        deny()
    if state in ("In Review", "Published"):
        category(doc.category, doc.company, active=True)
        verify_body(doc.body, document_kind(doc.document_kind))
    if state == "Published":
        for row in rows:
            if row.status == "Published" and row.name != doc.name:
                prior = frappe.get_doc(TEMPLATE, row.name, for_update=True)
                prior.status = "Superseded"
                persist(prior)
    doc.status = state
    persist(doc)
    return detail(doc.name)


def applicable(doc, company, department):
    if doc.company != company or doc.status != "Published" or doc.scope == "Department" and doc.department != department:
        deny()
    category(doc.category, company, active=True)


@business_whitelist(methods=["GET"])
def preview(name):
    doc = read(name)
    return sample_preview(doc, doc.body or "", doc.get("rich_body"))


def sample_preview(doc, body, markup):
    return dict(name=doc.name, revision=doc.revision, body=render_text(body, SAMPLE),
                html=render_html(markup or plain_html(body), SAMPLE))


@business_whitelist(methods=["POST"])
def preview_body(name, html):
    doc = read(name)
    if doc.authored_by != frappe.session.user or doc.status not in ("Draft", "Rejected"):
        deny()
    markup, body = rule(validated_html, html)
    verify_body(body, document_kind(doc.document_kind))
    return sample_preview(doc, body, markup)


def snapshot(name, company, department, patient, encounter, episode, lock=True, kind="Communication", visit_row=None, refs=()):
    from rehab.protocol_permissions import fields_allowed

    doc = read(name, lock=lock)
    applicable(doc, company, department)
    if document_kind(doc.document_kind) != document_kind(kind):
        frappe.throw("所选模板不适用于本类文书。")
    if "patient_name" in TOKEN.findall(doc.body) and not fields_allowed("Patient", {"patient_name"}):
        deny()
    fields = dict(patient_name=frappe.db.get_value("Patient", patient, "patient_name"), patient=patient,
                  encounter=encounter, episode=episode or "", date=nowdate())
    fields.update(company=company, department=department or "")
    keys = set(TOKEN.findall(doc.body))
    if keys & CHART_ONLY:
        if kind != "Chart" or not visit_row or visit_row["patient"] != patient or visit_row["name"] != encounter or visit_row["company"] != company:
            deny()
        fields.update(rule(chart_values, visit_row, refs, keys))
    rendered = render_text(doc.body, fields)
    rendered = text(rendered, "填入后的模板正文", TEXT_LIMITS[kind])
    result = dict(template=doc.name, title=doc.template_title, revision=doc.revision,
                  document_kind=kind, body=doc.body, rendered=rendered)
    if doc.get("rich_body") or keys & TABLE_FIELDS.keys():
        result["rendered_html"] = render_html(doc.rich_body or plain_html(doc.body), fields)
    return result


def usable(company, department, kind="Communication", *, with_scope=False):
    check_org(company)
    if department and not _visible_link("Medical Department", department):
        department = None
    rows = frappe.db.sql(f"""SELECT t.name,t.template_title,t.revision,t.scope,c.category_title,t.family_key FROM `tab{TEMPLATE}` t
        JOIN `tab{CATEGORY}` c ON c.name=t.category AND c.company=t.company AND c.enabled=1
        LEFT JOIN `tab{CATEGORY}` p ON p.name=c.parent_category
        WHERE t.company=%s AND t.status='Published'
          AND COALESCE(NULLIF(t.document_kind,''),'Communication')=%s
          AND (COALESCE(c.parent_category,'')='' OR p.enabled=1)
          AND ((t.scope='Personal' AND t.authored_by=%s) OR (t.scope='Department' AND t.department=%s) OR t.scope='Institution')
        ORDER BY t.template_title,t.name""", (company, document_kind(kind), frappe.session.user, department), as_dict=True)
    return [dict(value=row.name, label=f"{row.template_title} V{row.revision}",
                 **(dict(scope=row.scope, category=row.category_title, family=row.family_key) if with_scope else {})) for row in rows]


@business_whitelist(methods=["GET"])
def document_options(patient, encounter, episode=None, template=None, kind="Communication"):
    access()
    kind = document_kind(kind)
    if kind in ("Treatment","Chart"):
        deny()
    if kind == "Plan":
        from rehab import clinical_v8_store as source
    else:
        from rehab import document_v10_store as source
    source.access()
    if kind != "Communication" and not source.doctor():
        deny()
    context = source.context
    visit = context(patient, encounter, episode or "")
    if template:
        return snapshot(template, visit.company, visit.medical_department, patient, encounter, episode, lock=False, kind=kind)
    return usable(visit.company, visit.medical_department, kind)


@business_whitelist(methods=["GET"])
def treatment_options(name, template=None):
    from rehab.execution_api import _own, _read
    from rehab.execution_draft_api import latest, resolved_template
    from rehab.execution_draft_rules import bound_template
    from rehab.protocol_api import checked

    task, _, run = _read(name)
    _own(task, run)
    if run.status != "Running":
        frappe.throw("只有进行中的本人执行可以套用治疗记录模板。")
    current = latest(run)
    if template:
        return resolved_template(task, run, template, current, lock=False)
    choices = usable(run.company, task.department, "Treatment")
    frozen = checked(bound_template, current, run) if current and current.status in ("Saved", "Prepared") else None
    if frozen and frozen["template"] not in {row["value"] for row in choices}:
        choices.insert(0, dict(value=frozen["template"], label=f"{frozen['title']} V{frozen['revision']}（本次已保留）"))
    return choices
