"""Private, append-only encounter charts. Suite Drive never receives clinical text."""

import re
from html import escape
import frappe
from bs4 import BeautifulSoup
from rehab import assessment_api, charge_access as A, doctor_workstation as station
from rehab import medical_templates as templates
from rehab import patient_episode_api as episodes
from rehab import physician_note_payload as payload_codec
from rehab.assessment_rules import digest
from rehab.clinical_v8_reports import marker
from rehab.function_access import business_whitelist
from rehab.medical_template_format import clean_html, plain_text
from rehab.protocol_api import actor_lock
from rehab.rehab.doctype.rehab_physician_note.rehab_physician_note import inserting
from rehab.screening_api import atomic

NOTE = "Rehab Physician Note"
ORDER = "Rehab Order"
TASK = "Rehab Assessment Task"
SESSION = "Therapy Session"
TYPES = {"Chart": "康复病历", "Communication": "医患沟通", "Plan": "治疗计划"}
FIELDS = [
    "name",
    "patient",
    "company",
    "encounter_key",
    "author",
    "note_key",
    "revision",
    "status",
    "creation",
]


def deny():
    A.fail("当前账号无法读取该病历或关联来源，请核对就诊、机构及授权。", frappe.PermissionError)


def visit(key, patient, write=False):
    station.clinician()
    if write:
        actor_lock()
    row = station.source(key, active=write, lock=write)
    if row.patient != patient or not station.identities(row.company):
        deny()
    return row


def identity(doc):
    row = station.V.public(doc)
    return {
        k: row.get(k)
        for k in (
            "patient",
            "patient_name",
            "sex",
            "age",
            "company",
            "department",
            "name",
            "kind",
            "date",
            "time",
            "practitioner_name",
        )
    }


def episode_options(patient, key):
    rows = (
        station.quiet(lambda: episodes.list_episodes(patient, key)["episodes"], validation=True)
        or []
    )
    return [dict(value=row["name"], label=row.get("title") or row["name"]) for row in rows]


def template_choice(doc, key, name, kind, episode, lock=False, refs=()):
    templates.access()
    if kind not in TYPES:
        deny()
    if episode and episode not in {r["value"] for r in episode_options(doc.patient, key)}:
        deny()
    master = templates.read(name, lock=lock)
    if master.scope == "Personal" and master.authored_by != frappe.session.user:
        deny()
    snap = templates.snapshot(
        name,
        doc.company,
        doc.medical_department,
        doc.patient,
        doc.name,
        episode or "",
        lock=lock,
        kind=kind,
        visit_row=station.V.public(doc),
        refs=refs,
    )
    if "{{episode}}" in snap["body"] and not episode:
        A.fail("此模板包含疗程编号，请先选择本次就诊关联的疗程。")
    html = snap.get("rendered_html") or "".join(
        "<p>" + escape(line) + "</p>" for line in snap["rendered"].splitlines()
    )
    return dict(
        html=clean_html(html),
        template=dict(
            name=name,
            kind=kind,
            title=snap["title"],
            revision=snap["revision"],
            episode=episode or "",
        ),
    )


@business_whitelist(methods=["GET"])
def preview_template(key, patient, name, kind, episode=""):
    doc = visit(key, patient)
    return A.no_store(template_choice(doc, key, name, kind, episode))


@business_whitelist(methods=["POST"])
def preview_selection(data):
    v = A.payload(data, {"key", "patient", "name", "kind", "episode", "refs"})
    key = A.text(v.get("key"), 160)
    doc = visit(key, v.get("patient"))
    refs = references_for(doc, v.get("refs"))
    if any(current["stamp"] != requested["stamp"] for current, requested in zip(refs, v["refs"])):
        A.fail("引用内容已更新，请重新选择后再套用模板。")
    return A.no_store(template_choice(doc, key, A.text(v.get("name")), A.text(v.get("kind")),
                                      A.text(v.get("episode"), 140, True), refs=refs))


def options(doc):
    templates.access()
    return [
        dict(**row, kind=k, group=label)
        for k, label in TYPES.items()
        for row in templates.usable(doc.company, doc.medical_department, k, with_scope=True)
    ]


def require_fields(dt, fields):
    A.require(dt, "read")
    if not set(fields).issubset(A.fields(dt, fields)):
        deny()


def same(doc, visit_doc):
    if doc.patient != visit_doc.patient or doc.company != visit_doc.company or doc.docstatus == 2:
        deny()


def check_link(doc, visit_doc):
    same(doc, visit_doc)
    if (
        doc.get("inpatient_record" if visit_doc.doctype == station.V.IP else "patient_encounter")
        != visit_doc.name
    ):
        deny()


def summary(kind, name, doc, lock=False):
    if kind=="progress":
        from rehab import assessment_progress
        return assessment_progress.references(doc,name,lock)
    if kind=="initial_report":
        from rehab.initial_assessment import chart_source
        return chart_source(doc,name,lock)
    if kind == "assessment":
        require_fields(
            TASK,
            [
                "patient",
                "company",
                "status",
                "patient_encounter",
                "inpatient_record",
                "assessment_template",
                "total_score",
                "assessed_at",
            ],
        )
        row = assessment_api._read_task(name, lock=lock)
        check_link(row, doc)
        if (
            row.status != "Completed"
            or row.docstatus != 1
            or marker(name, lock=lock)["status"] != "Current"
        ):
            deny()
        value = assessment_api._public_task(row)
        title = value.get("template_name_snapshot") or value.get("assessment_template")
        if not title:
            deny()
        body = [
            str(value.get("assessed_at") or ""),
            str(value["total_score"]) + " 分" if value.get("total_score") is not None else "",
            value.get("conclusion"),
        ]
    elif kind == "order":
        require_fields(ORDER, station.NATIVE_FIELDS)
        row = A.checked(ORDER, name, lock=lock)
        check_link(row, doc)
        if row.status != "Authorized":
            deny()
        title = row.therapy_type
        body = [
            "已下达",
            str(row.start_date) + " 至 " + str(row.end_date),
            f"计划 {row.sessions_planned} 次",
            row.frequency,
            row.clinical_notes,
        ]
    elif kind == "session":
        require_fields(
            SESSION,
            [
                "patient",
                "company",
                "rehab_order",
                "therapy_type",
                "start_date",
                "start_time",
                "practitioner",
            ],
        )
        row = A.checked(SESSION, name, lock=lock)
        same(row, doc)
        if row.docstatus != 1 or not row.rehab_order:
            deny()
        require_fields(
            ORDER, ["patient", "company", "therapy_type", "patient_encounter", "inpatient_record"]
        )
        order = A.checked(ORDER, row.rehab_order, lock=lock)
        check_link(order, doc)
        if row.therapy_type != order.therapy_type:
            deny()
        title = row.therapy_type
        body = [
            str(row.start_date) + " " + str(row.start_time or ""),
            "已提交",
            row.practitioner,
            row.rehab_order,
        ]
        for field in A.fields(SESSION, ["duration", "therapy_details", "notes"]):
            value = row.get(field)
            if isinstance(value, (int, float)) and field == "duration":
                body.append(str(value) + " 分钟")
            elif isinstance(value, str):
                body.append(plain_text(clean_html(value)))
    else:
        deny()
    item = dict(kind=kind, name=name, title=title, body=" · ".join(str(v) for v in body if v))
    return dict(**item, stamp=digest(item))


def lookup(doc, kind):
    if kind=="progress":
        from rehab import assessment_progress
        return assessment_progress.references(doc)
    if kind=="initial_report":
        from rehab.initial_assessment import chart_source
        current=chart_source(doc)
        return [current] if current else []
    field = "inpatient_record" if doc.doctype == station.V.IP else "patient_encounter"
    filters = {"patient": doc.patient, "company": doc.company, field: doc.name}
    if kind == "assessment":
        dt = TASK
        filters.update(status="Completed", docstatus=1)
    elif kind == "order":
        dt = ORDER
        filters.update(status="Authorized")
    elif kind == "session":
        require_fields(ORDER, list(filters))
        orders = A.query(ORDER, fields=["name"], filters=filters, limit=None)
        if not orders:
            return []
        dt = SESSION
        filters = {
            "patient": doc.patient,
            "company": doc.company,
            "rehab_order": ["in", [r.name for r in orders]],
            "docstatus": 1,
        }
    else:
        deny()
    require_fields(dt, [k for k in filters if k != "docstatus"])
    rows = A.query(
        dt, fields=["name"], filters=filters, order_by="creation desc,name desc", limit=101
    )
    result = []
    for row in rows:
        item = station.quiet(lambda: summary(kind, row.name, doc), validation=True)
        if item:
            result.append(item)
    return result


@business_whitelist(methods=["GET"])
def references(key, patient, kind):
    doc = visit(key, patient)
    rows = lookup(doc, kind)
    return A.no_store(dict(rows=rows[:100], truncated=len(rows) > 100))


def references_for(doc, refs, writing=False):
    if not isinstance(refs, list) or len(refs) > 30:
        A.fail("每份病历最多引用 30 条资料。")
    result = []
    seen = set()
    for ref in refs:
        if not isinstance(ref, dict) or set(ref) != {"kind", "name", "stamp"}:
            deny()
        kind = A.text(ref["kind"])
        name = A.text(ref["name"])
        if (kind, name) in seen:
            A.fail("请勿重复引用同一来源。")
        seen.add((kind, name))
        value = summary(kind, name, doc, lock=writing)
        if value["stamp"] != ref["stamp"] and writing:
            A.fail("引用内容发生变化，请移除该项并重新引用后保存。")
        result.append(value)
    return result


def _payload(row):
    try:
        return payload_codec.decode(row.payload_json, row.payload_digest)
    except (ValueError, RecursionError):
        A.fail("病历版本校验失败，请保留当前编辑内容并联系管理员。")


def header(row):
    return {k: str(row.get(k)) if k == "creation" else row.get(k) for k in FIELDS}


def _get(row):
    doc = frappe.get_doc(NOTE, row.name)
    if any(
        doc.get(k) != row.get(k)
        for k in ("patient", "company", "encounter_key", "note_key", "author", "revision", "status")
    ):
        deny()
    return _payload(doc)


def original(current, row):
    if row.patient != current.patient or row.company != current.company:
        deny()
    if row.author != frappe.session.user and row.status != "Completed":
        deny()
    doc = station.source(row.encounter_key)
    if doc.patient != current.patient or doc.company != current.company:
        deny()
    return doc


def visible(row, current):
    doc = original(current, row)
    payload = _get(row)
    if row.author != frappe.session.user:
        references_for(doc, [{k: r[k] for k in ("kind", "name", "stamp")} for r in payload["refs"]])
    return dict(**header(row), title=payload["title"])


def _history(doc, offset):
    rows = frappe.db.sql(
        """select n.name,n.patient,n.company,n.encounter_key,n.author,n.note_key,n.revision,n.status,n.creation
        from `tabRehab Physician Note` n where patient=%s and company=%s and (author=%s or status='Completed')
        and not exists (select 1 from `tabRehab Physician Note` r where r.note_key=n.note_key and r.revision>n.revision)
        order by n.creation desc,n.name desc limit 26 offset %s""",
        (doc.patient, doc.company, frappe.session.user, offset),
        as_dict=True,
    )
    history = []
    for row in rows[:25]:
        view = station.quiet(lambda: visible(row, doc), validation=True)
        if view:
            history.append(view)
    return dict(history=history, next_offset=offset + 25 if len(rows) > 25 else None)


@business_whitelist(methods=["GET"])
def older(key, patient, offset):
    doc = visit(key, patient)
    if not re.fullmatch("[0-9]{1,8}", str(offset)):
        A.fail("请刷新历史病历列表。")
    return A.no_store(_history(doc, int(offset)))


@business_whitelist(methods=["GET"])
def workspace(key, patient):
    doc = visit(key, patient)
    writable = bool(station.quiet(lambda: station.source(key, active=True), validation=True))
    return A.no_store(
        dict(
            patient=patient,
            key=key,
            identity=identity(doc),
            preference_key=templates.preference_key(),
            writable=writable,
            **_history(doc, 0),
            templates=station.quiet(lambda: options(doc), validation=True) if writable else [],
            episodes=episode_options(patient, key) if writable else [],
        )
    )


@business_whitelist(methods=["GET"])
def detail(key, patient, note_key, revision=None):
    doc = visit(key, patient)
    filters = dict(note_key=A.text(note_key, 64), company=doc.company, patient=patient)
    rows = frappe.get_all(
        NOTE, filters=filters, fields=FIELDS, order_by="revision desc", limit_page_length=0
    )
    if not rows:
        deny()
    latest = rows[0]
    old = original(doc, latest)
    own = latest.author == frappe.session.user
    if not own:
        rows = [latest]
    row = (
        next((r for r in rows if str(r.revision) == str(revision)), None)
        if revision is not None
        else latest
    )
    if not row or row.author != latest.author or row.encounter_key != latest.encounter_key:
        deny()
    body = _get(row)
    allowed = []
    for ref in body["refs"]:
        current = station.quiet(lambda: summary(ref["kind"], ref["name"], old), validation=True)
        if not current:
            if not own:
                deny()
            allowed.append(dict(unavailable=True))
        else:
            allowed.append(dict(**ref, changed=current["stamp"] != ref["stamp"]))
    return A.no_store(
        dict(
            **header(row),
            **review_status(row, old),
            client_id=body["client_id"] if own else None,
            title=body["title"],
            html=body["html"],
            identity=body["identity"],
            refs=allowed,
            template=body["template"],
            versions=[
                dict(revision=r.revision, creation=str(r.creation), status=r.status) for r in rows
            ],
            editable=bool(
                own
                and key == latest.encounter_key
                and latest.status == "Draft"
                and station.quiet(lambda: station.source(key, active=True), validation=True)
            ),
        )
    )


def _body(value):
    try:
        safe = clean_html(value)
    except ValueError:
        A.fail("病历正文格式无效或超出 12 万字符。")
    if BeautifulSoup(value, "html.parser").find(
        ["img", "iframe", "audio", "video", "object", "embed", "style", "script", "svg"]
    ):
        A.fail("病历仅支持文字、列表和表格，不能嵌入外部资源。")
    return safe


@business_whitelist(methods=["POST"])
def check_outpatient(data):
    """Review the exact editor snapshot before locking it. No draft or visit writes."""
    from rehab.intake_review import check_sections

    v = A.payload(data, {"key", "patient", "html"})
    doc = visit(A.text(v.get("key"), 160), v.get("patient"))
    if doc.doctype != station.V.PE:
        deny()
    body = _body(v.get("html"))
    result = check_sections(doc, body)
    text = plain_text(body)
    result["unresolved"] = bool(not text or re.search(r"\{\{|\}\}", text))
    return A.no_store(result)


@business_whitelist(methods=["POST"])
@atomic
def save(data):
    v = A.payload(
        data,
        {
            "key",
            "patient",
            "client_id",
            "expected",
            "title",
            "html",
            "refs",
            "template",
            "complete",
        },
    )
    key = A.text(v.get("key"), 160)
    doc = visit(key, v.get("patient"), True)
    client = A.text(v.get("client_id"), 64)
    if not re.fullmatch("[a-f0-9]{32}", client):
        A.fail("病历草稿标识无效。")
    expected = v.get("expected")
    if type(expected) is not int or expected < 0:
        deny()
    if type(v.get("complete")) is not bool:
        deny()
    author = frappe.session.user
    note_key = digest([author, doc.company, doc.patient, key, client])
    prior = frappe.get_all(
        NOTE,
        filters={"note_key": note_key},
        fields=FIELDS,
        order_by="revision desc",
        limit_page_length=1,
    )
    last = prior[0] if prior else None
    previous = _get(last) if last else None
    if last and (
        last.author != author
        or last.encounter_key != key
        or last.patient != doc.patient
        or last.company != doc.company
    ):
        deny()
    markup = _body(v.get("html"))
    title = A.text(v.get("title"), 100)
    if v["complete"] and (not plain_text(markup) or re.search(r"\{\{|\}\}", plain_text(markup))):
        A.fail("请填写病历正文并处理未替换的模板字段后再完成。")
    refs = references_for(doc, v.get("refs"), True)
    template = v.get("template")
    if template is not None and not (previous and previous.get("template") == template):
        if not isinstance(template, dict):
            deny()
        origin = template_choice(
            doc,
            key,
            A.text(template.get("name")),
            A.text(template.get("kind")),
            A.text(template.get("episode"), 140, True),
            True,
            refs=refs,
        )
        if origin["template"] != template:
            A.fail("模板已更新，请重新选择。")
    status = "Completed" if v["complete"] else "Draft"
    body = dict(
        client_id=client,
        title=title,
        html=markup,
        refs=refs,
        identity=identity(doc),
        template=template,
    )
    if (
        last
        and last.status == status
        and body == previous
        and expected in (last.revision, last.revision - 1)
    ):
        return A.no_store(header(last))
    if expected != (last.revision if last else 0) or last and last.status != "Draft":
        A.fail("病历已在其他窗口更新或完成，本次内容未覆盖新版本。请先保留本次内容并重新打开。")
    revision = expected + 1
    encoded = payload_codec.encode(body)
    checksum = digest(body)
    row = frappe.get_doc(
        dict(
            doctype=NOTE,
            author=author,
            patient=doc.patient,
            company=doc.company,
            encounter_key=key,
            note_key=note_key,
            revision=revision,
            revision_key=digest([note_key, revision]),
            status=status,
            payload_json=encoded,
            payload_digest=checksum,
        )
    )
    token = inserting.set(True)
    try:
        row.insert(ignore_permissions=True)
    finally:
        inserting.reset(token)
    # Do not acknowledge a revision that cannot round-trip. @atomic rolls it back.
    stored = frappe.db.get_value(NOTE, row.name, ["payload_json", "payload_digest"])
    if not stored or stored[0] != encoded or stored[1] != checksum:
        A.fail("病历保存校验失败，本次写入已回滚。请保留当前编辑内容并联系管理员。")
    return A.no_store(header(row))


REVIEW = "Rehab Physician Note Review"


def review_status(row, original_visit):
    from rehab.function_access import company_function

    if row.status != "Completed" or not frappe.db.table_exists(REVIEW):
        return {}
    review = frappe.db.get_value(
        REVIEW,
        {"revision_name": row.name},
        ["reviewer", "decision", "comment", "creation"],
        as_dict=True,
    )
    allowed = (
        not review
        and frappe.session.user != row.author
        and company_function("Rehab Chart Reviewer", original_visit.company)
        and bool(station.identities(original_visit.company))
    )
    return dict(review=review, can_review=bool(allowed))


@business_whitelist(methods=["POST"])
@atomic
def review(data):
    v = A.payload(
        data, {"key", "patient", "note_key", "revision", "decision", "comment", "confirm"}
    )
    if (
        v.get("confirm") is not True
        or v.get("decision") not in ("通过", "需补充")
        or type(v.get("revision")) is not int
    ):
        A.fail("请核对病历版本并确认审核意见。")
    comment = A.text(v.get("comment"), 500)
    actor_lock()
    latest = frappe.db.sql(
        "select name,revision from `tabRehab Physician Note` where note_key=%s order by revision desc limit 1 for update",
        (A.text(v.get("note_key"), 64),),
        as_dict=True,
    )
    if not latest or latest[0].revision != v["revision"]:
        deny()
    current = detail(v.get("key"), v.get("patient"), v.get("note_key"), v["revision"])
    if not current.get("can_review") or current.get("name") != latest[0].name:
        deny()
    if any(ref.get("changed") or ref.get("unavailable") for ref in current["refs"]):
        A.fail("病历引用来源已变化，请先核对原始资料。")
    frappe.get_doc(
        dict(
            doctype=REVIEW,
            name=frappe.generate_hash(length=24),
            revision_name=latest[0].name,
            reviewer=frappe.session.user,
            decision=v["decision"],
            comment=comment,
        )
    ).db_insert()
    return A.no_store(dict(saved=True))
