"""Explicit, immutable actual department entry records, tied to source visits."""
from rehab.function_access import business_whitelist, business_functions
from contextvars import ContextVar
import frappe
from frappe.model.document import Document
from frappe.utils import get_datetime,now_datetime
from rehab import patient_center_api as pc
from rehab.patient_portal_rules import text,digest
from rehab.protocol_api import checked,request_key
from rehab.screening_api import atomic
from rehab.permissions import is_manager

DT='Rehab Department Entry'
_write=ContextVar('rehab_department_entry_write',default=False)
class RehabDepartmentEntry(Document):
    def validate(self):
        if not self.is_new() or not _write.get() or self.recorded_by!=frappe.session.user:
            frappe.throw('入科登记只能通过工作台追加。',frappe.PermissionError)
    def on_trash(self,*args,**kwargs):frappe.throw('入科登记保留历史，不能删除或更名。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash

def context(patient,encounter):
    pc.access();person=pc.patient_doc(patient);_,selected=pc.encounter_context(person,checked(text,encounter,'就诊',160))
    if not selected or not selected.get('source_access',True) or not selected.get('department'):
        frappe.throw('请选择有权读取且已记录科室的具体就诊。',frappe.PermissionError)
    return person,selected

def latest(person,selected):
    return frappe.db.get_value(DT,{'patient':person.name,'company':selected['company'],'encounter_key':selected['key'],'department':selected['department']},
        ['name','entered_at','recorded_at','recorded_by','evidence','previous'],as_dict=True,order_by='creation desc, name desc')

@business_whitelist(methods=['POST'])
def get_entry(patient,encounter):
    person,selected=context(patient,encounter)
    roles=set(business_functions());can_write=bool(is_manager() or roles.intersection({'Rehab Physician','Rehab Clinical Reviewer','Rehab Nurse','Rehab Therapist'}))
    return dict(entry=latest(person,selected),department=selected['department'],can_write=can_write,
        notice='人工登记的实际入科时间；HIS 接口未接通，不以入院或床位入住时间推算。')

@business_whitelist(methods=['POST'])
@atomic
def record_entry(patient,encounter,entered_at,evidence,expected_previous='',request_id=None,confirmed=False):
    person,selected=context(patient,encounter)
    if not (is_manager() or set(business_functions()).intersection({'Rehab Physician','Rehab Clinical Reviewer','Rehab Nurse','Rehab Therapist'})):
        frappe.throw('当前岗位不能登记入科时间。',frappe.PermissionError)
    if confirmed not in (True,1,'1') or not entered_at:frappe.throw('请核对患者、就诊和实际入科时间。')
    at=get_datetime(entered_at);now=now_datetime()
    if at>now:frappe.throw('实际入科时间不能晚于当前时间。')
    if selected['kind']=='Inpatient Record' and selected.get('starts_at') and at<get_datetime(selected['starts_at']):
        frappe.throw('入科时间不能早于本次实际入院时间。')
    evidence=checked(text,evidence,'时间来源或核对依据',2000)
    key=request_key('department-entry',request_id);sig=digest([person.name,selected['key'],selected['department'],str(at),evidence,expected_previous or ''])
    frappe.db.sql('select name from `tabPatient` where name=%s for update',(person.name,))
    existing=frappe.db.get_value(DT,{'request_key':key},['name','request_digest'],as_dict=True)
    if existing:
        if existing.request_digest!=sig:frappe.throw('同一请求编号不能用于不同登记。')
        return get_entry(person.name,selected['key'])
    previous=latest(person,selected)
    if (previous.name if previous else '')!=(expected_previous or ''):frappe.throw('入科登记已变化，请刷新后重试。')
    doc=frappe.get_doc(dict(doctype=DT,patient=person.name,company=selected['company'],encounter_key=selected['key'],department=selected['department'],
        entered_at=at,recorded_by=frappe.session.user,recorded_at=now,evidence=evidence,previous=previous.name if previous else None,request_key=key,request_digest=sig))
    token=_write.set(True)
    try:doc.insert(ignore_permissions=True)
    finally:_write.reset(token)
    return get_entry(person.name,selected['key'])
