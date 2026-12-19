"""Department-scoped pre-registrations. Only a human review may write Patient or Encounter."""

import json
import secrets

import frappe
from frappe.utils import getdate, now_datetime
from frappe.utils.password import encrypt, decrypt

from rehab import charge_access as A, patient_visit_console as V, patient_mpi_api as M
from rehab import intake_rules as rules, medical_staff as staff
from rehab.assessment_rules import digest
from rehab.function_access import business_whitelist
from rehab.patient_v7_models import controlled
from rehab.role_catalog import BOOKING
from rehab.screening_api import atomic

R = V.R
ADMIN = "康复系统管理员"
HIS = "intake_his"
SELF = "intake_self"
LINK = "intake_mpi_binding"
END = "intake_resolved"


def deny():
    A.fail("当前账户或机构科室未获授权。", frappe.PermissionError)


def parse(fn, *args):
    try:
        return fn(*args)
    except ValueError as exc:
        A.fail(str(exc))


def operator():
    return frappe.session.user == "Administrator" or bool({BOOKING, ADMIN} & A.roles())


def scope(company, department):
    V.access()
    if not operator() or not A.can(V.PE, "create") or not {"sex", "dob"}.issubset(R.fields()):
        deny()
    A.checked("Company", A.text(company))
    A.checked("Medical Department", A.text(department))
    if frappe.session.user != "Administrator" and ADMIN not in A.roles():
        own = V.P.registrar_scope(frappe.session.user)
        if not own or not own.includes(company, department):
            deny()
    return digest([company, department])


def append(action, target, key, extra, *, person=None, encounter=None, stamp=None):
    with controlled():
        return frappe.get_doc(
            dict(
                doctype=R.OP,
                actor=frappe.session.user,
                action=action,
                target=target,
                request_id=key,
                request_digest=stamp or digest(extra),
                patient=person,
                encounter_key=encounter,
                refs_json="[]",
                receipt_json="{}",
                extra_json=json.dumps(extra, ensure_ascii=False),
            )
        ).insert(ignore_permissions=True)


def one(action, column, value, lock=False):
    if column not in ("target", "request_id", "name"):
        deny()
    rows = frappe.db.sql(
        f"""select name,creation,patient,encounter_key,request_id,target,request_digest,extra_json
      from `tabRehab Patient Operation` where action=%s and {column}=%s limit 2"""
        + (" for update" if lock else ""),
        (action, value),
        as_dict=True,
    )
    if len(rows) > 1:
        A.fail("办理依据存在冲突，请联系管理员核对。")
    return rows[0] if rows else None


def result(row):
    if not row:
        return dict(status="pending")
    return dict(status=json.loads(row.extra_json)["status"])


def sources():
    config = frappe.conf.get("rehab_intake_his") or {}
    return config if isinstance(config, dict) else {}


def configured(item):
    return (
        isinstance(item, dict)
        and item.get("enabled") == 1
        and isinstance(item.get("departments"), list)
        and bool(item.get("source"))
        and bool(item.get("company"))
    )


def his_access():
    user = frappe.session.user
    item = sources().get(user)
    if user in ("Administrator", "Guest") or not configured(item):
        deny()
    R.actor_lock()
    return item


def binding(key, lock=False):
    mapping = one(LINK, "target", key, lock)
    if not mapping:
        return None
    root = M.root(M.identity_for(mapping.patient))
    if root.patient != mapping.patient or root.name != json.loads(mapping.extra_json)["identity"]:
        A.fail("患者主索引已调整，请由管理员核对原绑定。")
    return mapping.patient


@business_whitelist(methods=["POST"])
@atomic
def exchange(data):
    """Authenticated inbound adapter. No patient details or local IDs in the response."""
    config = his_access()
    p = A.payload(
        data,
        (
            "action",
            "registration_id",
            "mpi_id",
            "department",
            "profile",
            "date",
            "practitioner",
            "visit_type",
            "appointment_type",
        ),
    )
    action = p.get("action")
    company = config["company"]
    frappe.db.sql("select name from tabCompany where name=%s for update", company)
    origin = [company, parse(rules.identifier, config["source"])]
    reg = parse(rules.identifier, p.get("registration_id"))
    key = "his:" + digest([*origin, reg])
    existing = one(HIS, "request_id", key, True)
    if action in ("status", "cancel"):
        if not existing:
            return A.no_store(dict(status="unknown"))
        meta = json.loads(existing.extra_json)
        if meta["department"] not in config["departments"]:
            deny()
        end = one(END, "target", existing.name, True)
        if action == "cancel" and not end:
            end = append(END, existing.name, "stop:" + key, dict(status="cancelled"))
        return A.no_store(result(end))
    if action != "register":
        A.fail("仅支持 register、status、cancel。")
    department = A.text(p.get("department"))
    if (
        department not in config["departments"]
        or not frappe.db.exists("Medical Department", department)
        or not frappe.db.exists("Company", company)
    ):
        deny()
    mpi = digest([*origin, parse(rules.identifier, p.get("mpi_id"))])
    if existing:
        if json.loads(existing.extra_json)["department"] not in config["departments"]:
            deny()
        if existing.request_digest != digest(p):
            A.fail("挂号编号已使用且内容不同，不能覆盖原记录。")
        return A.no_store(result(one(END, "target", existing.name, True)))
    today = str(getdate())
    if p.get("date") != today or p.get("visit_type") not in ("初诊", "复诊"):
        A.fail("仅接收本站当天的初诊或复诊挂号。")
    details = dict(
        profile=parse(rules.profile, p.get("profile"), today),
        number=reg,
        source=origin[1],
        mpi=mpi,
        practitioner=A.text(p.get("practitioner")),
        appointment_type=A.text(p.get("appointment_type")),
        visit_type=p["visit_type"],
    )
    if not frappe.db.exists(
        "Healthcare Practitioner",
        dict(name=details["practitioner"], department=department, status="Active"),
    ) or not frappe.db.exists("Appointment Type", details["appointment_type"]):
        A.fail("请核对接诊医生、科室及接诊类型映射。")
    doctor = frappe.get_doc("Healthcare Practitioner", details["practitioner"])
    if not staff.doctor_ok(doctor, company) or staff._owned_company(doctor) != company:
        A.fail("请核对接诊医生所属机构及人员状态。")
    append(
        HIS,
        digest([company, department]),
        key,
        dict(
            company=company,
            department=department,
            day=today,
            sealed=encrypt(json.dumps(details, ensure_ascii=False)),
        ),
        stamp=digest(p),
    )
    return A.no_store(dict(status="pending"))


def stash(key, value, seconds):
    if not frappe.cache.set(
        frappe.cache.make_key("intake:" + key),
        encrypt(json.dumps(value, ensure_ascii=False)),
        ex=seconds,
    ):
        A.fail("暂时无法生成有效凭据，请重试。")


def stored(key):
    value = frappe.cache.get(frappe.cache.make_key("intake:" + key))
    return json.loads(decrypt(value)) if value else None


def source(name, lock=False):
    row = one(HIS, "name", name, lock) or one(SELF, "name", name, lock)
    if not row:
        deny()
    meta = json.loads(row.extra_json)
    if scope(meta["company"], meta["department"]) != row.target:
        deny()
    return row, meta


def details(row, meta):
    return (
        json.loads(decrypt(meta["sealed"]))
        if meta.get("sealed")
        else stored("self:" + row.request_id)
    )


@business_whitelist(methods=["POST"])
def inbox(data):
    p = A.payload(data, ("company", "department", "page"))
    company, department = p.get("company"), p.get("department")
    context = scope(company, department)
    page = A.integer(p.get("page", 1), 1, 10000)
    rows = frappe.db.sql(
        """select r.name,r.action,r.creation,r.request_id,r.extra_json from `tabRehab Patient Operation` r
      where r.target=%s and r.action in (%s,%s) and (r.action=%s or r.creation>=date_sub(%s,interval 2 hour))
      and not exists(select 1 from `tabRehab Patient Operation` e where e.action=%s and e.target=r.name)
      order by r.creation,r.name limit 21 offset %s""",
        (context, HIS, SELF, HIS, now_datetime(), END, (page - 1) * 20),
        as_dict=True,
    )
    entries = []
    for row in rows[:20]:
        meta = json.loads(row.extra_json)
        item = details(row, meta)
        if not item:
            continue
        entries.append(
            dict(
                name=row.name,
                code=item["number"],
                his=row.action == HIS,
                patient_name=item["profile"]["first_name"],
                created=str(row.creation),
                expired=meta["day"] != str(getdate()),
            )
        )
    return A.no_store(
        dict(
            rows=entries,
            more=len(rows) > 20,
            his=any(
                configured(item)
                and item["company"] == company
                and department in item["departments"]
                for item in sources().values()
            ),
        )
    )


def person_match(patient, profile, lock=False):
    person = R.checked(patient, lock=lock)
    if person.status != "Active" or not rules.matches(
        profile, person.patient_name, person.sex, person.dob
    ):
        A.fail("档案未启用或姓名、性别、出生日期不一致，请核对身份。")
    identity = M.identity_for(person.name)
    if lock:
        identity = frappe.get_doc(M.IDENTITY, identity.name, for_update=True)
    if M.root(identity).name != identity.name:
        A.fail("该档案已合并，请核对最新主索引。")
    return person


def review(row, meta, item, lock=False):
    profile = item["profile"]
    known = binding(item["mpi"], lock) if "mpi" in item else None
    values = dict(
        **profile, rehab_registration_source="院内转入" if known or "mpi" in item else "人工登记"
    )
    if "rehab_registration_source" not in R.creation_fields():
        values.pop("rehab_registration_source")
    draft = frappe.new_doc("Patient")
    draft.update(values)
    report, stamp = R.duplicates(draft)
    options = []
    for candidate in report["candidates"]:
        if known and candidate["name"] != known:
            continue
        if rules.matches(
            profile, candidate["patient_name"], candidate["sex"], candidate.get("dob")
        ):
            options.append(
                dict(
                    value=candidate["name"],
                    label=candidate["name"] + " · " + (candidate.get("mobile") or "未登记电话"),
                )
            )
    if known:
        person_match(known, profile, lock)
        options = [dict(value=known, label=known + " · 已绑定主索引")]
    return dict(
        candidates=options,
        known=bool(known),
        possible=report["has_possible_duplicates"],
        create=not known
        and A.can("Patient", "create")
        and set(values).issubset(R.creation_fields()),
        stamp=digest([row.name, row.request_digest, stamp, known]),
    ), values


@business_whitelist(methods=["POST"])
def doctors(data):
    p = A.payload(data, ("name", "keyword"))
    row, meta = source(A.text(p.get("name")))
    if not details(row, meta) or one(END, "target", row.name):
        A.fail("登记已处理或过期，请刷新。")
    return A.no_store(
        V.P.options(
            meta["company"],
            "",
            meta["department"],
            A.text(p.get("keyword"), 80, empty=True),
            intake_scope=V.P.registrar_scope(frappe.session.user),
        )
    )


@business_whitelist(methods=["POST"])
def inspect(data):
    p = A.payload(data, ("name",))
    row, meta = source(A.text(p.get("name")))
    item = details(row, meta)
    if not item or one(END, "target", row.name):
        A.fail("登记已处理或过期，请刷新。")
    view, _ = review(row, meta, item)
    return A.no_store(
        dict(
            **view,
            profile=item["profile"],
            number=item["number"],
            practitioner=item.get("practitioner"),
            visit_type=item.get("visit_type"),
            appointment_type=item.get("appointment_type"),
            day=meta["day"],
        )
    )


@business_whitelist(methods=["POST"])
@atomic
def resolve(data):
    p = A.payload(
        data,
        (
            "name",
            "confirm",
            "action",
            "patient",
            "stamp",
            "reason",
            "practitioner",
            "appointment_type",
            "visit_type",
            "duplicates",
        ),
    )
    R.actor_lock()
    name = A.text(p.get("name"))
    _, metadata = source(name)
    # Same lock order as HIS cancellation and new assignments.
    frappe.db.sql("select name from tabCompany where name=%s for update", metadata["company"])
    row, meta = source(name, True)
    prior = one(END, "target", row.name, True)
    if prior:
        if prior.request_digest != digest(p):
            A.fail("该登记已处理，请刷新核对。")
        if prior.encounter_key:
            V.checked(prior.encounter_key)
        return A.no_store(dict(**result(prior), key=prior.encounter_key))
    reason = V.plain(p.get("reason"), 500)
    if p.get("confirm") is not True:
        A.fail("请核对身份和登记资料。")
    if p.get("action") == "reject":
        append(
            END,
            row.name,
            "reject:" + row.name,
            dict(status="rejected", reason=reason),
            stamp=digest(p),
        )
        return A.no_store(dict(status="rejected"))
    item = details(row, meta)
    if p.get("action") != "accept" or not item or meta["day"] != str(getdate()):
        A.fail("仅可接收当日有效登记，请重新核对。")
    view, values = review(row, meta, item, True)
    if view["stamp"] != p.get("stamp"):
        A.fail("候选患者或主索引已变化，请重新核对。")
    patient = p.get("patient")
    if patient:
        if patient not in [o["value"] for o in view["candidates"]]:
            deny()
        person_match(patient, item["profile"], True)
    else:
        if not view["create"] or view["known"]:
            deny()
        args = dict(request_id=secrets.token_hex(20), reason="现场核对建档", values=values)
        preview = R.preview_save(args)
        patient = R.confirm_save(
            dict(token=preview["token"], duplicates_confirmed=p.get("duplicates") is True)
        )["name"]
    now = now_datetime().replace(microsecond=0)
    visit = dict(
        patient=patient,
        company=meta["company"],
        encounter_date=str(now.date()),
        encounter_time=str(now.time()),
        rehab_visit_reason=reason,
    )
    for key in ("practitioner", "appointment_type", "visit_type"):
        visit["rehab_visit_type" if key == "visit_type" else key] = item.get(key) or A.text(
            p.get(key)
        )
    preview = V.preview_save(
        dict(values=visit, reason="现场核对挂号", request_id=secrets.token_hex(20))
    )
    if preview["has_possible_duplicates"]:
        A.fail("本科室已有进行中的门诊，请先核对原就诊。重复申请可在接待服务退回。")
    key = V.confirm_save(dict(token=preview["token"]))["key"]
    if V.checked(key).medical_department != meta["department"]:
        A.fail("接诊科室与挂号科室不一致。")
    if "mpi" in item and not view["known"]:
        identity = M.identity_for(patient)
        authority = digest([meta["company"], item["source"]])
        bindings = frappe.db.sql(
            """select extra_json from `tabRehab Patient Operation`
                    where patient=%s and action=%s for update""",
            (patient, LINK),
            as_dict=True,
        )
        if any(json.loads(r.extra_json).get("authority") == authority for r in bindings):
            A.fail("此患者已关联同一来源的其他主索引，请核对后再办理。")
        append(
            LINK,
            item["mpi"],
            "mpi:" + row.name,
            dict(identity=identity.name, authority=authority),
            person=patient,
        )
    append(
        END,
        row.name,
        "accept:" + row.name,
        dict(status="accepted"),
        person=patient,
        encounter=key,
        stamp=digest(p),
    )
    return A.no_store(dict(status="accepted", key=key))
