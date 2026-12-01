"""Only the authenticated patient's explicitly issued clinical documents."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import now_datetime
from rehab.protocol_api import checked
from rehab.patient_portal_rules import text, page
from rehab.patient_portal_permissions import portal_account
from rehab.patient_portal_api import own, patient_lock, as_user
from rehab.screening_api import atomic
from rehab.consent_rules import CASE
from rehab.consent_sources import current, source, deny, filtered_read
from rehab.consent_api import result, do_capture, save, event


def owned(name, lock=False):
    if not portal_account(): deny()
    name=checked(text, name, '文书编号')
    row=frappe.db.get_value(CASE, {'name': name, 'portal_user': frappe.session.user}, 'name')
    if not row: deny()
    if lock: frappe.db.sql(f'select name from `tab{CASE}` where name=%s for update nowait', (name,))
    return frappe.get_doc(CASE, name, for_update=lock)


def readable(name, lock=False):
    case=owned(name, lock)
    grant, _=own(case.access, lock=lock)
    if case.patient!=grant.patient or case.company!=grant.company: deny()
    # Both the hospital portal issuer and the clinical issuer retain source access.
    source(case.source_doctype, case.source_name, grant.granted_by, lock, ready=False)
    doc, snapshot, fresh=current(case, lock)
    if snapshot['participants']['Patient']['user']!=frappe.session.user: deny()
    return case, snapshot, fresh


@business_whitelist(methods=['POST'])
@rate_limit(limit=120, seconds=60, user_based=True, ip_based=False)
def get_cases(access_name, page_number=1):
    grant, _=own(access_name); p=checked(page, page_number)
    names=frappe.get_all(CASE, filters={'access': grant.name, 'portal_user': frappe.session.user}, pluck='name', order_by='creation desc,name desc', limit_page_length=2001)
    if len(names)>2000: frappe.throw('文书过多，请联系医院核对归档。')
    out=[]
    for name in names:
        value=filtered_read(lambda: readable(name))
        if not value: continue
        case, snapshot, fresh=value
        out.append(dict(name=name, title=snapshot['title'], status=case.status, issued_at=case.issued_at, fresh=fresh))
    return dict(rows=out[(p-1)*20:p*20], page=p, has_more=len(out)>p*20)


@business_whitelist(methods=['POST'])
def get_case(name):
    case, snapshot, fresh=readable(name)
    return result(case, snapshot, fresh, 'Patient', patient=True)


@business_whitelist(methods=['POST'])
@atomic
def capture_signature(name, expected_digest, content):
    patient_lock(); case, snapshot, fresh=readable(name, True)
    do_capture(case, snapshot, fresh, 'Patient', expected_digest, content)
    return get_case(name)


@business_whitelist(methods=['POST'])
def get_owned_handles(page_number=1):
    if not portal_account(): deny()
    p=checked(page, page_number)
    rows=frappe.get_all(CASE, filters={'portal_user': frappe.session.user, 'status': ['in', ['Open', 'Collected']]}, pluck='name', order_by='creation desc,name desc', limit_start=(p-1)*30, limit_page_length=31)
    return dict(rows=[dict(name=n, can_withdraw=True) for n in rows[:30]], page=p, has_more=len(rows)>30)


@business_whitelist(methods=['POST'])
@atomic
def withdraw(name, reason):
    patient_lock(); case=owned(name, True); reason=checked(text, reason, '撤回说明', 2000)
    if case.status=='Withdrawn': return dict(name=case.name, status=case.status)
    if case.status not in ('Open', 'Collected'): frappe.throw('该文书已关闭，既有记录保留。')
    case.update(dict(status='Withdrawn', closed_by=frappe.session.user, closed_at=now_datetime(), close_reason=reason))
    save(case, 'withdraw'); event(case, 'Patient withdrew', reason)
    # Revoked source access must not prevent withdrawal or expose copied identities.
    return dict(name=case.name, status=case.status)
