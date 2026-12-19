"""Purpose-limited reception passes. Public requests never assume a staff session."""

from datetime import timedelta
import secrets

import frappe
from frappe.utils import getdate, now_datetime

from rehab import charge_access as A, patient_visit_console as V, outpatient_queue as Q
from rehab import intake_hub as H, intake_rules as rules, medical_staff as staff
from rehab.assessment_rules import digest
from rehab.function_access import business_whitelist
from rehab.role_catalog import BOOKING
from rehab.screening_api import atomic

TTL = {"register": 600, "screen": 28800, "arrive": 120}


def unavailable():
    A.fail("服务码不可用或已过期，请联系登记台。", frappe.PermissionError)


def grant_key(kind, scope):
    return digest(["outpatient-pass", kind, scope])


def revoke_key(g):
    if g["kind"] == "register":
        return grant_key("register", [g["issuer"], g["scope"]])
    return grant_key(g["kind"], g["key"] if g.get("key") else g["scope"])


def enabled(g):
    user = g["issuer"]
    if g["day"] != str(getdate()) or not frappe.db.get_value("User", user, "enabled"):
        return False
    if user == "Administrator":
        return True
    roles = frappe.get_roles(user)
    for dt, key in (("Company", "company"), ("Medical Department", "department")):
        if not frappe.has_permission(dt, "read", doc=g[key], user=user):
            return False
    if not frappe.has_permission(V.PE, "create", user=user):
        return False
    if H.ADMIN in roles:
        return True
    if BOOKING not in roles or not g.get("profile"):
        return False
    person = frappe.get_doc(staff.TYPE, g["profile"])
    return (
        person.user_id == user
        and person.status == "Active"
        and staff._employee_active(person)
        and staff._owned_company(person) == g["company"]
        and person.department == g["issuer_department"]
    )


@business_whitelist(methods=["POST"])
@atomic
def issue(data):
    p = A.payload(data, ("company", "department", "kind", "key", "modified", "version", "revoke"))
    kind = p.get("kind")
    if kind not in TTL:
        H.deny()
    company, department = p.get("company"), p.get("department")
    context = H.scope(company, department)
    grant = dict(
        issuer=frappe.session.user,
        company=company,
        department=department,
        day=str(getdate()),
        scope=context,
        kind=kind,
    )
    profile = V.P.registrar_scope(frappe.session.user)
    if profile:
        grant.update(
            profile=profile.profile,
            issuer_department=frappe.db.get_value(staff.TYPE, profile.profile, "department"),
        )
    if kind == "arrive":
        doc = V.checked(p.get("key"), "write", True)
        if (
            doc.doctype != V.PE
            or doc.company != company
            or doc.medical_department != department
            or str(doc.encounter_date) != grant["day"]
        ):
            H.deny()
        info = Q.current(doc, True)
        A.version(doc, p.get("modified"))
        if (
            info.get("version", "") != (p.get("version") or "")
            or V.started(doc.name, True)
            or "arrive" not in Q.available(doc, "waiting", info)
        ):
            A.fail("候诊状态已变化，请刷新后重新核对。")
        if info.get("event") not in (None, "redirect"):
            H.deny()
        grant.update(
            key=p["key"],
            patient=doc.patient,
            modified=str(doc.modified),
            version=info.get("version", ""),
        )
    if not enabled(grant):
        H.deny()
    slot = revoke_key(grant)
    seconds = TTL[kind]
    if p.get("revoke") is True:
        H.stash(slot, "revoked", seconds)
        return A.no_store(dict(revoked=True))
    token = secrets.token_urlsafe(32)
    handle = digest(token)
    H.stash(handle, grant, seconds)
    H.stash(slot, handle, seconds)
    return A.no_store(dict(token=token, seconds=seconds))


def valid(handle, g):
    if not g or H.stored(revoke_key(g)) != handle or not enabled(g):
        unavailable()


def display(g):
    # Read only ticket numbers for recent calls in this granted department.
    now = now_datetime()
    rows = frappe.db.sql(
        """select distinct d.name,d.patient from `tabPatient Encounter` d
        inner join `tabRehab Patient Operation` e on e.target=d.name and e.patient=d.patient
        where d.company=%s and d.medical_department=%s and d.encounter_date=%s and d.docstatus=0
        and d.status='Open' and coalesce(d.inpatient_record,'')='' and coalesce(d.emergency_record,'')=''
        and e.action in ('patient_visit_queue_call','patient_visit_queue_recall') and e.creation>=%s
        and not exists(select 1 from `tabRehab Patient Operation` a where a.target=d.name and a.action='patient_visit_start')""",
        (g["company"], g["department"], g["day"], now - timedelta(minutes=5)),
        as_dict=True,
    )
    visits = [(frappe._dict(doctype=V.PE, **r), None, "") for r in rows]
    calls = sorted(
        (
            r
            for r in Q.events(visits).values()
            if r.get("ticket", "").isdigit() and r["event"] in ("call", "recall")
        ),
        key=lambda r: r["at"],
        reverse=True,
    )
    return dict(tickets=[dict(number=c["ticket"], at=c["at"]) for c in calls[:8]], updated=str(now))


def arrive(g, handle, name):
    # Serialize with staff edits, other scanners and the start-of-care transition.
    person = frappe.get_doc("Patient", g["patient"], for_update=True)
    doc = frappe.get_doc(V.PE, g["key"][3:], for_update=True)
    valid(handle, g)
    if (
        person.status != "Active"
        or person.patient_name != name
        or doc.patient != person.name
        or doc.company != g["company"]
        or doc.medical_department != g["department"]
        or doc.status != "Open"
        or str(doc.encounter_date) != g["day"]
        or str(doc.modified) != g["modified"]
        or V.limitation(doc)
        or not V.occurred(doc)
        or V.started(doc.name, True)
        or V.has_rehab_links(doc.name, True)
    ):
        unavailable()
    info = Q.current(doc, True)
    if info.get("version", "") != g["version"] or info.get("event") not in (None, "redirect"):
        unavailable()
    ticket = Q.issue_ticket()
    V.record(
        doc,
        "qr-" + handle,
        "queue_arrive",
        digest([g, handle]),
        "现场扫码确认到诊",
        [
            dict(field="queue_ticket", label="候诊号", before="", after=ticket),
            dict(field="issuer", before="", after=g["issuer"]),
        ],
    )
    return dict(ticket=ticket)


def register(g, handle, values):
    profile = H.parse(rules.profile, values, g["day"])
    frappe.db.sql("select name from tabUser where name=%s for update", g["issuer"])
    valid(handle, g)
    key = "self:" + handle
    if H.one(H.SELF, "request_id", key, True):
        unavailable()
    number = "S" + secrets.token_hex(4).upper()
    H.stash("self:" + key, dict(number=number, profile=profile), 7200)
    H.append(
        H.SELF,
        g["scope"],
        key,
        dict(day=g["day"], company=g["company"], department=g["department"], issuer=g["issuer"]),
    )
    return dict(number=number)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@atomic
def portal(data):
    frappe.flags.disable_traceback = True
    p = A.payload(data, ("token", "action", "confirm", "profile", "name"))
    if frappe.session.user != "Guest" or not rules.valid_token(p.get("token")):
        unavailable()
    handle = digest(p["token"])
    g = H.stored(handle)
    valid(handle, g)
    action = p.get("action")
    kind = g["kind"]
    if action == "open":
        if kind == "register" and H.one(H.SELF, "request_id", "self:" + handle):
            unavailable()
        if kind == "arrive" and frappe.db.exists(
            H.R.OP, dict(request_id="visit:qr-" + handle, action="patient_visit_queue_arrive")
        ):
            unavailable()
        public = dict(kind=kind, company=g["company"], department=g["department"], day=g["day"])
        if kind == "screen":
            public.update(display(g))
        return A.no_store(public)
    if action != kind or p.get("confirm") is not True or kind == "screen":
        unavailable()
    # Limit attempts per live QR without recording any patient values.
    key = frappe.cache.make_key("intake:tries:" + handle)
    tries = frappe.cache.incr(key)
    if tries == 1:
        frappe.cache.expire(key, TTL[kind])
    if tries > 5:
        unavailable()
    return A.no_store(
        register(g, handle, p.get("profile"))
        if kind == "register"
        else arrive(g, handle, p.get("name"))
    )
