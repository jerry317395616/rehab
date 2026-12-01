"""Hospital-verified, independently reviewed replacement of a patient account."""
from rehab.function_access import business_whitelist
import frappe
from frappe.model import get_permitted_fields
from frappe.utils import now_datetime
from rehab.knowledge_api import fresh_authority
from rehab.knowledge_permissions import staff
from rehab.patient_identity_models import request_digest
from rehab.patient_identity_rules import decision
from rehab.patient_portal_permissions import base_query, native_scope, portal_account
from rehab.patient_portal_rules import consent, digest, page, text
from rehab.permissions import is_manager
from rehab.protocol_api import actor_lock, checked, request_key, version
from rehab.protocol_permissions import fields_allowed
from rehab.screening_api import atomic
from rehab.screening_rules import screening_operation

RECOVERY = 'Rehab Patient Identity Recovery'
FIELDS = ('name', 'patient', 'company', 'old_user', 'new_user', 'patient_modified',
          'identity_reference', 'requested_by', 'requested_at', 'status', 'reviewed_by',
          'reviewed_at', 'review_note', 'modified')


def deny():
    frappe.throw('没有当前患者身份恢复资料的访问权限。', frappe.PermissionError)


def manager(patient=None, company=None):
    if not staff() or not is_manager() or not fields_allowed(RECOVERY, set(FIELDS)):
        deny()
    if patient and company and not native_scope(patient, company):
        deny()


def save(doc):
    with screening_operation('patient-identity-recovery'):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def read(name, lock=False):
    manager(); name = checked(text, name, '恢复申请编号')
    if lock:
        frappe.db.sql(f'select name from `tab{RECOVERY}` where name=%s for update nowait', (name,))
    doc = frappe.get_doc(RECOVERY, name, for_update=lock)
    manager(doc.patient, doc.company)
    if doc.request_digest != request_digest(doc):
        frappe.throw('身份恢复申请摘要不一致。')
    return doc


def projection(doc):
    return {field: doc.get(field) for field in FIELDS}


@business_whitelist(methods=['POST'])
def list_requests(company, page_number=1):
    manager(); company = checked(text, company, '机构')
    from rehab.assessment_api import _visible_link
    if not _visible_link('Company', company):
        deny()
    p = checked(page, page_number); scope = base_query(dt=RECOVERY)
    rows = frappe.db.sql(f'select name,patient,company,status,requested_at from `tab{RECOVERY}` '
                         f'where ({scope}) and company=%s order by creation desc,name desc limit 21 offset {(p-1)*20}',
                         (company,), as_dict=True)
    return dict(requests=rows[:20], page=p, has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
def get_request(name):
    return dict(request=projection(read(name)))


@business_whitelist(methods=['POST'])
@atomic
def create_request(patient, company, new_user, identity_reference, request_id, identity_confirmed=False):
    patient=checked(text,patient,'患者');company=checked(text,company,'机构');new_user=checked(text,new_user,'新本人账号')
    manager(patient,company);actor_lock();checked(consent,identity_confirmed)
    reference=checked(text,identity_reference,'实际身份核对依据',1000)
    frappe.db.sql('select name from tabPatient where name=%s for update nowait',(patient,))
    person=frappe.get_doc('Patient',patient,for_update=True)
    if person.status!='Active' or not portal_account(new_user) or person.user_id==new_user:
        frappe.throw('须选择有效患者和不同的专用患者本人账号。')
    key=request_key('patient-identity-recovery',request_id)
    value=dict(doctype=RECOVERY,patient=patient,company=company,old_user=person.user_id or None,
               new_user=new_user,patient_modified=person.modified,identity_reference=reference,
               requested_by=frappe.session.user,requested_at=now_datetime(),status='Submitted',
               active_key=digest([patient]),request_key=key)
    draft=frappe.get_doc(value);draft.request_digest=request_digest(draft)
    previous=frappe.db.get_value(RECOVERY,{'request_key':key},['name','request_digest'],as_dict=True)
    if previous:
        if previous.request_digest!=draft.request_digest:
            frappe.throw('该请求编号已用于其他身份恢复申请。')
        return get_request(previous.name)
    if frappe.db.exists(RECOVERY,{'active_key':draft.active_key}):
        frappe.throw('该患者已有待处理身份恢复申请。')
    return dict(request=projection(save(draft)))


@business_whitelist(methods=['POST'])
@atomic
def decide_request(name, expected_modified, action, reason, identity_confirmed=False):
    actor_lock(); doc=read(name,True);version(doc,expected_modified)
    outcome=checked(decision,doc.status,doc.requested_by,frappe.session.user,action)
    reason=checked(text,reason,'实际处理依据',1000)
    if action=='apply':
        checked(consent,identity_confirmed)
        frappe.db.sql('select name from tabPatient where name=%s for update nowait',(doc.patient,))
        person=frappe.get_doc('Patient',doc.patient,for_update=True)
        manager(doc.patient,doc.company)
        # Coordinate account/author changes with the independent authorization
        # read and the native Patient write in this transaction.
        frappe.db.sql('select name from tabUser where name=%s for update nowait',(doc.new_user,))
        frappe.db.sql('select name from tabUser where name=%s for update nowait',(doc.requested_by,))
        with fresh_authority():
            manager(doc.patient,doc.company)
            if not is_manager(doc.requested_by) or not native_scope(doc.patient,doc.company,doc.requested_by) or not portal_account(doc.new_user):
                deny()
            current_person=frappe.get_doc('Patient',doc.patient)
            current_person.check_permission('write')
            if 'user_id' not in set(get_permitted_fields('Patient',user=frappe.session.user,permission_type='write')):
                deny()
        version(person,str(doc.patient_modified))
        if person.status!='Active' or (person.user_id or '')!=(doc.old_user or '') or person.user_id==doc.new_user:
            frappe.throw('患者身份或账号关联已变化，请重新核对。')
        # Native Patient hooks enforce unrevoked grants, account uniqueness and
        # competing identity writes. This never creates consent or a grant.
        person.user_id=doc.new_user;person.save()
    doc.update(dict(status=outcome,
                    active_key=None,reviewed_by=frappe.session.user,reviewed_at=now_datetime(),review_note=reason))
    save(doc)
    return dict(request=projection(doc))
