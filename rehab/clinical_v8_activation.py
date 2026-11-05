"""Activate independently approved path revisions only at their hospital effective time."""
import frappe
from frappe.utils import now_datetime

def tick():
    from rehab import clinical_v8_store as S
    if not frappe.db.table_exists(S.RECORD):return
    frappe.set_user('Administrator')
    names=frappe.get_all(S.RECORD,filters={'kind':'Path','status':'Scheduled','effective_at':['<=',now_datetime()]},pluck='name',limit_page_length=100)
    for i,name in enumerate(names):
        savepoint='v8_activation_'+str(i);frappe.db.savepoint(savepoint)
        try:
            doc=S.read(name,True,'Path')
            if doc.status!='Scheduled':continue
            S.context(doc.patient,doc.encounter_key,doc.patient_episode,True)
            if doc.reviewer not in (doc.author,None) and S.V.live_roles(doc.reviewer)&{'Rehab Physician','Rehab Clinical Reviewer'}:
                S.staff(doc.reviewer,doc.patient,doc.encounter_key,doc.company,True)
            else:frappe.throw('原审核岗位失效，须重新临床核对。')
            prior=S.read(doc.previous_record,True,'Path')
            if prior.status not in ('Effective','In Progress'):frappe.throw('原路径状态已变更，不能自动替换。')
            prior.status='Superseded';S.save(prior,'Superseded At Approved Effective Time',doc.name)
            doc.status='Effective';S.save(doc,'Approved Path Effective Time Reached')
        except (frappe.ValidationError,frappe.PermissionError):
            frappe.db.rollback(save_point=savepoint);frappe.clear_messages()
        except Exception:
            frappe.db.rollback(save_point=savepoint);frappe.log_error(title='V8 path activation failed')
