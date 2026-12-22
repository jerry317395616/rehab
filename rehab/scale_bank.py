"""Desk console for drafting, comparing and atomically publishing scale revisions."""
from rehab.function_access import business_whitelist, business_functions

import json

import frappe
from frappe.utils import now_datetime

from rehab import assessment_profile_api as P, charge_access as A
from rehab.assessment_api import _visible_link
from rehab.assessment_profile_rules import EVENT, NATIVE_FIELD, PROFILE, SCHEMA, apply_profile, exported, normalize
from rehab.assessment_profile_sources import TEMPLATE, library_staff, own_access, set_native, source, template_allowed
from rehab.assessment_rules import base_snapshot, digest, integer, named_answers, run_rule_cases, score_evaluation, total_bounds
from rehab.followup_models import same
from rehab.patient_portal_rules import canonical, text
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation

PARAMETER = "Patient Assessment Parameter"
NATIVE_WRITE_FIELDS = ("assessment_name", "assessment_description", "parameters", "scale_min", "scale_max")
HEADERS = (*P.PUBLIC, "source_stamp", "baseline_profile")
PRIVATE = ("Draft", "Pending Review", "Rejected")
VISIBLE_STATES = ("Draft", "Pending Review", "Rejected", "Published", "Withdrawn", "Superseded")


def plain(value, label, limit, blank=False):
    return P.checked(text, value, label, limit, blank)


def proposed(value):
    value = A.payload(value, ("title", "description", "source_reference", "reviewer", "items", "rules", "self_report"))
    items = value.get("items")
    if not isinstance(items, list) or len(items) > 500:
        A.fail("最多可维护 500 道题目。")
    rows = []
    for row in items:
        row = A.payload(row, ("parameter", "description", "kind", "minimum", "maximum", "options"))
        if row.get("kind") not in ("Range", "Choices"):
            A.fail("请选择有效的计分方式。")
        options = row.get("options")
        if not isinstance(options, list) or len(options) > 30:
            A.fail("每道题最多可维护 30 个分值选项。")
        choices = []
        for option in options:
            option = A.payload(option, ("score", "label"))
            score = None if option.get("score") is None else P.checked(integer, option["score"])
            choices.append(dict(score=score, label=plain(option.get("label", ""), "分值说明", 500, True)))
        lower = None if row.get("minimum") is None else P.checked(integer, row["minimum"])
        upper = None if row.get("maximum") is None else P.checked(integer, row["maximum"])
        rows.append(dict(parameter=plain(row.get("parameter", ""), "题目", 140, True),
                         description=plain(row.get("description", ""), "评分说明", 3000, True),
                         kind=row["kind"], minimum=lower, maximum=upper, options=choices))
    body = dict(title=plain(value.get("title", ""), "量表名称", 140),
                description=plain(value.get("description", ""), "量表说明", 4000, True),
                source_reference=plain(value.get("source_reference", ""), "评分依据及权属", 4000, True),
                reviewer=plain(value.get("reviewer", ""), "指定审核人", 140, True), items=rows)
    if "self_report" in value:
        if type(value["self_report"]) is not bool:
            A.fail("患者自评设置无效。")
        body["self_report"]=value["self_report"]
    if value.get("rules") is not None:
        body["rules"] = A.payload(value["rules"], (
            "applicability", "questions", "dimensions", "bands", "norms", "missing", "minimum_answered",
            "total_mode", "rounding", "precision", "direction", "cases", "comparisons",
        ))
    if any(char in body["title"] for char in "<>") or len(canonical(body)) > 2_000_000:
        A.fail("量表名称含无效字符，或题目内容过大。")
    return body


def native_payload(native, name=None):
    return dict(
        name=native.name if native else name,
        assessment_description=native.assessment_description or "" if native else "",
        scale_min=native.scale_min or 0 if native else 0,
        scale_max=native.scale_max or 0 if native else 0,
        parameters=[dict(assessment_parameter=row.assessment_parameter) for row in native.parameters] if native else [],
    )


def stamp(native):
    if not native:
        return "new"
    return digest([native_payload(native), native.get(NATIVE_FIELD) or ""])


def normalized(body, native):
    items = []
    for index, entry in enumerate(body["items"], 1):
        row = {"idx": index, **entry}
        row["description"] = row["description"] or row["parameter"]
        if row["kind"] == "Choices":
            row.update(minimum=None, maximum=None)
        else:
            row["options"] = []
        items.append(row)
    data = native_payload(native, body["title"])
    data.update(assessment_description=body["description"],
                parameters=[dict(assessment_parameter=row["parameter"]) for row in items])
    if not native and score_bounds(items):
        scores = [score for row in items for score in (
            [option["score"] for option in row["options"]] if row["kind"] == "Choices" else [row["minimum"], row["maximum"]]
        )]
        data.update(scale_min=min(scores), scale_max=max(scores))
    base = P.checked(base_snapshot, data)
    extra = {k:body[k] for k in ("rules","self_report") if k in body}
    return P.checked(normalize, dict(schema=SCHEMA, title=body["title"],
                                    source_reference=body["source_reference"],
                                    base_snapshot=base, base_digest=digest(base), items=items, **extra))


def content_snapshot(content, name="preview", version=1):
    return P.checked(apply_profile, content["base_snapshot"], exported(content, name, version))


def validate_revision_document(doc, old):
    content = json.loads(doc.content_json)
    if doc.status == "Draft":
        content = proposed(content)
    else:
        content = P.checked(normalize, content)
    if canonical(content) != doc.content_json or digest(content) != doc.content_digest or doc.title != content["title"]:
        A.fail("修订稿的内容与摘要不一致。")
    key = digest([doc.template, doc.version]) if doc.template else digest(["unbound-scale", doc.request_key])
    if doc.version_key != key or (doc.status != "Draft" and doc.template and doc.template != content["base_snapshot"]["template"]):
        A.fail("修订稿的量表来源与版本不一致。")
    if old:
        mutable = {"status", "reviewed_by", "reviewed_at", "review_note", "active_key"}
        if old.status == "Draft":
            mutable.update(("title", "reviewer", "content_json", "content_digest"))
        if old.status == "Pending Review" and doc.status == "Published" and not old.template and old.source_stamp == "new":
            mutable.update(("template", "version_key"))
        same(doc, old, mutable)
        if (old.status, doc.status) not in {
            ("Draft", "Draft"), ("Draft", "Pending Review"), ("Pending Review", "Published"),
            ("Pending Review", "Rejected"), ("Pending Review", "Withdrawn"), ("Published", "Superseded"),
            ("Published", "Withdrawn"), ("Superseded", "Withdrawn"),
        }:
            A.fail("量表修订状态已变化，请刷新。")
        if old.status == "Draft" and doc.created_by != frappe.session.user:
            P.deny("只有编制人可以维护草稿。")
    elif doc.status != "Draft" or doc.created_by != frappe.session.user:
        P.deny("须由编制人创建草稿。")
    if doc.status not in ("Draft", "Withdrawn") and (not doc.reviewer or doc.reviewer == doc.created_by):
        A.fail("须指定另一位临床审核人。")
    if doc.status in ("Published", "Rejected") and (
        doc.reviewed_by != doc.reviewer or not doc.reviewed_at or not doc.review_note
    ):
        P.deny("须由指定临床审核人处理。")
    if doc.status == "Published" and (not doc.template or doc.active_key != digest(doc.template)):
        A.fail("当前发布版本必须绑定原生量表。")
    if doc.status != "Published" and doc.active_key:
        A.fail("只有发布版本可以占用生效标识。")


def visible(row):
    if row.status == "Draft":
        return row.created_by == frappe.session.user or P.library_manager()
    private = row.status in PRIVATE or not row.template
    return not private or P.library_manager() or frappe.session.user in (row.created_by, row.reviewer) or "Rehab Auditor" in business_functions()


def revision(name, lock=False):
    own_access()
    doc = frappe.get_doc(PROFILE, plain(name, "修订编号", 140), for_update=lock)
    if not visible(doc):
        P.deny()
    if doc.template:
        source(doc.template)
    if digest(json.loads(doc.content_json)) != doc.content_digest:
        A.fail("量表修订内容与摘要不一致。")
    return doc


def headers(filters):
    rows = frappe.get_all(PROFILE, fields=list(HEADERS), filters=filters, order_by="version desc, creation desc")
    return [{**row, "mine": row.created_by == frappe.session.user} for row in rows if visible(row)]


def baseline(native):
    if not native:
        return None
    published = frappe.db.get_value(PROFILE, {"template": native.name, "status": "Published"}, "name")
    return revision(published) if published else None


def seed(native, profile=None):
    if not native:
        return dict(title="", description="", items=[], source_reference="", reviewer="")
    data = native_payload(native)
    content = json.loads(profile.content_json) if profile else {}
    prior = {row["parameter"]: row for row in content.get("items", [])}
    items = []
    for row in data["parameters"]:
        name = row["assessment_parameter"]
        item = prior.get(name, dict(parameter=name, description=name, kind="Range",
                                    minimum=data["scale_min"], maximum=data["scale_max"], options=[]))
        items.append({key: value for key, value in item.items() if key != "idx"})
    title = profile.title if profile and profile.get("source_stamp") else native.assessment_name
    return dict(title=title, description=data["assessment_description"], source_reference=content.get("source_reference", ""),
                items=items, reviewer="", **{k:content[k] for k in ("rules","self_report") if k in content})


def review_candidates(template):
    if not P.writer():
        return []
    users = frappe.get_all("User", filters={"enabled": 1, "user_type": "System User"},
                           fields=["name", "full_name"], limit_page_length=5001)
    if len(users) > 5000:
        A.fail("审核人员目录超出查询范围，请联系管理员。")
    return [dict(name=user.name, label=user.full_name or user.name) for user in users
            if user.name != frappe.session.user and P.library_reviewer(user.name) and template_allowed(user.name)
            and (not template or _visible_link(TEMPLATE, template, user.name))]


def score_bounds(items):
    lows, highs = [], []
    for row in items:
        scores = [choice["score"] for choice in row["options"]] if row["kind"] == "Choices" else [row["minimum"], row["maximum"]]
        if scores and all(score is not None for score in scores) and (row["kind"] == "Choices" or scores[0] <= scores[-1]):
            lows.append(min(scores))
            highs.append(max(scores))
    return [sum(lows), sum(highs)] if lows and len(lows) == len(items) else None


@business_whitelist(methods=["GET"])
def get_catalog(keyword="", status="", current=1, page_size=20):
    own_access()
    keyword = plain(keyword or "", "量表名称", 120, True)
    if status and status not in (*VISIBLE_STATES, "Native"):
        A.fail("无效的量表状态。")
    A.require(TEMPLATE, "read")
    pattern = A.like(keyword)
    templates = A.query(TEMPLATE, fields=["name", "modified"], order_by="name", limit=None)
    names = {row.name for row in templates}
    grouped = {}
    if names:
        for row in headers({"template": ["in", list(names)]}):
            group = grouped.setdefault(row["template"], {})
            group.setdefault(row["status"], row)
    rows = []
    for row in templates:
        versions = grouped.get(row.name, {})
        active = versions.get("Published")
        opened = max((versions[state] for state in PRIVATE if state in versions),
                     key=lambda item: item["version"], default=None)
        if opened and active and opened["version"] < active["version"]:
            opened = None
        latest = opened or active or max(versions.values(), key=lambda item: item["version"], default=None)
        title = active["title"] if active and active["source_stamp"] else row.name
        if keyword and not any(keyword.casefold() in value.casefold() for value in (row.name, title)):
            continue
        rows.append(dict(key=row.name, template=row.name, modified=str(row.modified),
                         status=latest["status"] if latest else "Native",
                         active=active, revision=opened, latest=latest))
    filters = {"template": ["is", "not set"], "status": ["in", list(PRIVATE)]}
    if keyword:
        filters["title"] = ["like", pattern]
    for row in headers(filters):
        rows.append(dict(key=row["name"], template="", modified=str(row["modified"]), status=row["status"],
                         active=None, revision=row, latest=row))
    rows = [row for row in rows if not status or row["status"] == status or (status == "Published" and row["active"])]
    rows.sort(key=lambda row: (row["modified"], row["key"]), reverse=True)
    size = A.integer(page_size)
    offset = (A.integer(current, 1, 100000) - 1) * size
    data = []
    for row in rows[offset:offset + size]:
        if row["template"]:
            native = source(row["template"])
            doc = revision(row["active"]["name"]) if row["active"] else None
            body = seed(native, doc)
            label = body["title"]
        else:
            doc = revision(row["revision"]["name"])
            body = json.loads(doc.content_json)
            label = doc.title
        bounds = score_bounds(body["items"])
        if doc and doc.status == "Published" and "rules" in body:
            bounds = total_bounds(content_snapshot(json.loads(doc.content_json), doc.name, doc.version))
        data.append({**row, "title": label, "count": len(body["items"]), "range": bounds})
    return A.no_store(dict(data=data, total=len(rows), can_author=P.writer(),
                           can_packages=frappe.session.user=="Administrator" or "康复系统管理员" in A.roles(),
                           can_new=P.writer() and A.can(TEMPLATE, "create")))


@business_whitelist(methods=["GET"])
def get_editor(template="", name="", copy_from=""):
    own_access()
    if not P.writer():
        P.deny()
    draft = revision(name) if name else None
    if draft and (draft.status != "Draft" or draft.created_by != frappe.session.user):
        P.deny("只能继续编辑本人草稿。")
    copy = revision(copy_from) if copy_from else None
    if copy and (copy.status != "Rejected" or copy.created_by != frappe.session.user or draft):
        P.deny("只能从本人被退回的版本重新修订。")
    template = ((draft or copy).template or "") if draft or copy else template
    native = source(template) if template else None
    if not native:
        A.require(TEMPLATE, "create")
    active = baseline(native)
    values = seed(native, active)
    if draft:
        values = json.loads(draft.content_json)
    if copy:
        content = json.loads(copy.content_json)
        values = dict(title=copy.title, description=content["base_snapshot"]["description"],
                      source_reference=content["source_reference"], reviewer=copy.reviewer,
                      items=[{key: value for key, value in row.items() if key != "idx"} for row in content["items"]],
                      **{k:content[k] for k in ("rules","self_report") if k in content})
    return A.no_store(dict(template=template, stamp=draft.source_stamp if draft else stamp(native),
                           profile={key: draft.get(key) for key in HEADERS} if draft else None,
                           values=values,
                           reviewers=review_candidates(template)))


def assert_origin(doc, native):
    if doc.source_stamp != stamp(native):
        A.fail("生效量表或评分版本已变化，请从当前版本重新修订。", frappe.TimestampMismatchError)


def assert_reviewer(user, template):
    if user == frappe.session.user or not P.library_reviewer(user) or not template_allowed(user):
        P.deny("请选择另一位有量表审核权限的账号。")
    if template:
        source(template, user)


def native_right(doctype, right, user, fields, doc=None):
    meta = frappe.get_meta(doctype)
    levels = {0, *meta.get_permlevel_access(permission_type=right, user=user)}
    if not frappe.has_permission(doctype, right, doc=doc, user=user) or (
        user != "Administrator" and any(meta.get_field(field).permlevel not in levels for field in fields)
    ):
        P.deny("编制人缺少维护原生量表或评估参数的当前权限。")


def check_structure(content, native, user, apply=False):
    base = content["base_snapshot"]
    if native and native_payload(native) == native_values(base):
        return
    native_right(TEMPLATE, "write" if native else "create", user, NATIVE_WRITE_FIELDS, native)
    current = {row.assessment_parameter for row in native.parameters} if native else set()
    for row in base["parameters"]:
        name = row["parameter"]
        if name in current:
            continue
        if frappe.db.exists(PARAMETER, name):
            if not _visible_link(PARAMETER, name, user):
                P.deny("编制人无权使用新增的原生评估参数。")
            continue
        native_right(PARAMETER, "create", user, ("assessment_parameter",))
        if apply:
            frappe.get_doc(dict(doctype=PARAMETER, assessment_parameter=name)).insert(ignore_permissions=True)


def native_values(base):
    return dict(name=base["template"], assessment_description=base["description"],
                scale_min=base["scale_min"], scale_max=base["scale_max"],
                parameters=[dict(assessment_parameter=row["parameter"]) for row in base["parameters"]])


@business_whitelist(methods=["POST"])
@atomic
def save_draft(data):
    own_access()
    if not P.writer():
        P.deny()
    data = A.payload(data, ("name", "modified", "template", "stamp", "values", "request_id"))
    body = proposed(data.get("values"))
    P.actor_lock()
    old = revision(data["name"]) if data.get("name") else None
    template = old.template if old else data.get("template")
    native = source(template, lock=True) if template else None
    if old:
        doc = revision(old.name, True)
        P.version(doc, data.get("modified"))
        if doc.status != "Draft" or doc.created_by != frappe.session.user:
            P.deny("只能保存本人草稿。")
        assert_origin(doc, native)
    else:
        key = P.request_key("scale-bank-draft", data.get("request_id"))
        request_digest = digest([template or "", data.get("stamp"), body])
        existing = frappe.db.get_value(PROFILE, {"request_key": key}, ["name", "request_digest"], as_dict=True)
        if existing:
            if existing.request_digest != request_digest:
                A.fail("同一请求编号不能保存不同的草稿内容。")
            return get_version(existing.name)
        if data.get("stamp") != stamp(native):
            A.fail("生效版本已变化，请重新打开量表。", frappe.TimestampMismatchError)
        if not native:
            A.require(TEMPLATE, "create")
        version = frappe.db.sql(
            f"select coalesce(max(version), 0) from `tab{PROFILE}` where template=%s lock in share mode",
            (template,),
        )[0][0] + 1 if native else 1
        if version > 100:
            A.fail("同一量表最多保留 100 个评分版本。")
        base = baseline(native)
        doc = frappe.get_doc(dict(doctype=PROFILE, template=template, version=version,
                                  version_key=digest([template, version]) if native else digest(["unbound-scale", key]),
                                  status="Draft", created_by=frappe.session.user, source_stamp=stamp(native),
                                  baseline_profile=base.name if base else None,
                                  baseline_json=canonical(seed(native)) if native and not base else None,
                                  request_key=key, request_digest=request_digest))
    doc.update(dict(title=body["title"], reviewer=body["reviewer"] or None,
                    content_json=canonical(body), content_digest=digest(body)))
    P.save(doc)
    P.event(doc, "Draft Saved", "保存量表修订草稿")
    return get_version(doc.name)


@business_whitelist(methods=["POST"])
@atomic
def submit_revision(data):
    data = A.payload(data, ("name", "modified"))
    P.actor_lock()
    current = revision(data["name"])
    native = source(current.template, lock=True) if current.template else None
    doc = revision(current.name, True)
    P.version(doc, data.get("modified"))
    if not P.writer() or doc.status != "Draft" or doc.created_by != frappe.session.user:
        P.deny("只能提交本人草稿。")
    assert_origin(doc, native)
    body = json.loads(doc.content_json)
    assert_reviewer(doc.reviewer, doc.template)
    content = normalized(body, native)
    check_advanced(content, doc)
    if not native and frappe.db.exists(TEMPLATE, body["title"]):
        A.fail("该量表名称已存在，请在原量表上修订。")
    check_structure(content, native, doc.created_by)
    doc.update(dict(status="Pending Review", content_json=canonical(content), content_digest=digest(content)))
    P.save(doc)
    P.event(doc, "Submitted", "提交量表题目和评分规则供独立审核")
    return get_version(doc.name)


def review_allowed(doc):
    return doc.status == "Pending Review" and doc.reviewer == frappe.session.user and doc.created_by != frappe.session.user and P.library_reviewer()


def review_inbox_eligible():
    if not P.library_reviewer():
        return False
    try:
        own_access()
    except frappe.PermissionError:
        return False
    return True


@business_whitelist(methods=["GET"])
def get_my_pending_reviews():
    """Personal inbox, independent of catalogue management and patient selection."""
    if not review_inbox_eligible():
        return A.no_store(dict(eligible=False, items=[]))
    user = frappe.session.user
    # Unpublished first versions do not have a native template yet.
    candidates = frappe.get_all(
        PROFILE,
        filters={"status": "Pending Review", "reviewer": user, "created_by": ["!=", user]},
        fields=["name", "title", "version", "modified", "template"],
        order_by="modified asc, name asc",
    )
    items = []
    for row in candidates:
        if row.template:
            try:
                source(row.template)
            except (frappe.PermissionError, frappe.DoesNotExistError):
                continue
        items.append(dict(name=row.name, title=row.title, version=row.version, modified=row.modified))
    return A.no_store(dict(eligible=True, items=items))


def check_advanced(content, revision_doc):
    rules = content.get("rules")
    if rules is None:
        return
    for conversion in rules["comparisons"]:
        earlier = conversion["version"]
        if not revision_doc.template or earlier >= revision_doc.version or not frappe.db.exists(PROFILE, {
            "template": revision_doc.template, "version": earlier, "status": ["in", ["Published", "Superseded"]],
        }):
            A.fail("跨版本换算须引用本量表已发布的前序版本。")
    results = run_rule_cases(content_snapshot(content, revision_doc.name, revision_doc.version))
    failures = [row["label"] for row in results if not row["passes"]]
    if failures:
        A.fail("试算用例未通过：" + "、".join(failures[:10]))


@business_whitelist(methods=["GET"])
def get_version(name):
    doc = revision(name)
    native = source(doc.template) if doc.template else None
    previous = revision(doc.baseline_profile) if doc.baseline_profile else (
        baseline(native) if not doc.get("source_stamp") and doc.status == "Pending Review" else None
    )
    versions = headers({"template": doc.template}) if doc.template else []
    events = frappe.get_all(EVENT, filters={"profile": doc.name},
                           fields=["name", "actor", "action", "reason", "event_time"], order_by="creation desc")
    source_current = doc.source_stamp == stamp(native) if doc.get("source_stamp") else P.result(doc)["source_current"]
    return A.no_store(dict(profile={key: doc.get(key) for key in HEADERS}, content=json.loads(doc.content_json),
                           source_current=source_current, can_review=review_allowed(doc),
                           can_withdraw=bool(doc.template and P.writer() and doc.status == "Published" and
                                             (P.library_manager() or frappe.session.user in (doc.created_by, doc.reviewed_by))),
                           baseline=dict(profile={key: previous.get(key) for key in HEADERS}, content=json.loads(previous.content_json)) if previous else None,
                           original=json.loads(doc.baseline_json) if doc.get("baseline_json") else
                           seed(native) if native and not previous and not doc.get("source_stamp") else None,
                           versions=versions, events=events))


@business_whitelist(methods=["GET"])
def get_history(template):
    own_access()
    native = source(plain(template, "量表", 140))
    return A.no_store(headers({"template": native.name}))


@business_whitelist(methods=["POST"])
@atomic
def review_revision(data):
    data = A.payload(data, ("name", "modified", "decision", "reason", "clinical_confirmed", "rights_confirmed"))
    P.actor_lock()
    current = revision(data["name"])
    native = source(current.template, lock=True) if current.template else None
    doc = revision(current.name, True)
    P.version(doc, data.get("modified"))
    if not review_allowed(doc):
        P.deny("须由指定的另一位临床审核人处理。")
    reason = plain(data.get("reason", ""), "审核意见", 2000)
    decision = data.get("decision")
    if not doc.get("source_stamp"):
        P.review_profile(doc.name, data["modified"], decision, reason,
                         data.get("clinical_confirmed"), data.get("rights_confirmed"))
        return get_version(doc.name)
    if decision not in ("approve", "reject"):
        A.fail("无效的审核操作。")
    if decision == "approve":
        if not (P.checked(P.confirmation, data.get("clinical_confirmed"), "题目、评分及适用范围")
                and P.checked(P.confirmation, data.get("rights_confirmed"), "评分依据及内容权属")):
            A.fail("请确认已核对题目、评分、适用范围及内容权属。")
        assert_origin(doc, native)
        if not library_staff(doc.created_by) or not template_allowed(doc.created_by):
            P.deny("编制人已失去量表来源权限。")
        content = json.loads(doc.content_json)
        check_advanced(content, doc)
        if native:
            source(doc.template, doc.created_by)
        check_structure(content, native, doc.created_by, apply=True)
        base = content["base_snapshot"]
        creating = native is None
        if creating:
            if frappe.db.exists(TEMPLATE, base["template"]):
                A.fail("该量表名称已存在，请退回并从现有量表修订。")
            native = frappe.new_doc(TEMPLATE)
            native.assessment_name = base["template"]
        previous = baseline(native) if not creating else None
        if previous and previous.version >= doc.version:
            A.fail("已有更新版本发布，请从当前版本重新修订。")
        data_fields = native_values(base)
        data_fields.pop("name")
        if creating:
            native.update(data_fields)
            with screening_operation("assessment-profile"):
                native.insert(ignore_permissions=True)
            source(native.name, doc.created_by)
            source(native.name)
            doc.template = native.name
            doc.version_key = digest([doc.template, doc.version])
        elif native_payload(native) != native_values(base):
            native.update(data_fields)
        if previous:
            previous = revision(previous.name, True)
            previous.update(dict(status="Superseded", active_key=None))
            P.save(previous)
            P.event(previous, "Superseded", "由新版量表修订替代")
        doc.update(dict(status="Published", active_key=digest(doc.template)))
    else:
        doc.status = "Rejected"
    doc.update(dict(reviewed_by=frappe.session.user, reviewed_at=now_datetime(), review_note=reason))
    P.save(doc)
    if decision == "approve":
        with screening_operation("assessment-profile"):
            set_native(native, exported(doc.content_json, doc.name, doc.version))
    P.event(doc, doc.status, reason)
    return get_version(doc.name)


@business_whitelist(methods=["POST"])
def preview_scores(data):
    own_access()
    from rehab.assessment_advanced import normalize_context

    data = A.payload(data, ("name", "template", "values", "responses", "context", "compare", "cases_only"))
    prior = None
    if data.get("name"):
        doc = revision(data["name"])
        if doc.status == "Draft":
            P.deny("请从编辑器试算本次草稿。")
        content = json.loads(doc.content_json)
        snapshot = content_snapshot(content, doc.name, doc.version)
        prior = revision(doc.baseline_profile) if data.get("compare") and doc.baseline_profile else None
    else:
        if not P.writer():
            P.deny()
        native = source(data["template"]) if data.get("template") else None
        body = proposed(data.get("values"))
        body["source_reference"] = body["source_reference"] or "编辑器试算"
        content = normalized(body, native)
        snapshot = content_snapshot(content)
        prior = baseline(native) if data.get("compare") else None
    if data.get("cases_only"):
        return A.no_store(dict(cases=run_rule_cases(snapshot)))
    context = P.checked(normalize_context, data["context"]) if data.get("context") else None
    if content.get("rules") and not context:
        A.fail("请填写本次试算的评估上下文。")
    responses, total, details = P.checked(score_evaluation, snapshot, data.get("responses"), context=context, discard_hidden=True)
    result = dict(total=total, answered=details["answered"] if details else sum(row["answered"] for row in responses),
                  count=details["active"] if details else len(responses), range=list(total_bounds(snapshot)))
    if details is not None:
        result.update(details=details)
    if prior:
        old = content_snapshot(json.loads(prior.content_json), prior.name, prior.version)
        values = {item["parameter"]: response["score"] for item, response in zip(snapshot["parameters"], responses)}
        try:
            _, old_total, old_details = score_evaluation(old, named_answers(old, values), context=context, discard_hidden=True)
            result["comparison"] = dict(version=prior.version, total=old_total, details=old_details)
        except ValueError as error:
            result["comparison"] = dict(version=prior.version, error=str(error))
    return A.no_store(result)


@business_whitelist(methods=["POST"])
def withdraw(data):
    data = A.payload(data, ("name", "modified", "reason"))
    P.withdraw_profile(data["name"], data["modified"], data["reason"])
    return get_version(data["name"])
