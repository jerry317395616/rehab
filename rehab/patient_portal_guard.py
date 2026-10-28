"""Dedicated patient sessions never inherit general clinical API capabilities."""
import frappe
from rehab.patient_portal_rules import ROLE,allowed_request

def home_page(user):
    if user not in ('Guest','Administrator') and ROLE in frappe.get_roles(user):return '/rehab-patient'
    # Preserve an existing application's homepage hook for every other identity.
    own='rehab.patient_portal_guard.home_page'
    hooks=frappe.get_hooks('get_website_user_home_page') or []
    previous=[h for h in hooks if h!=own]
    return frappe.get_attr(previous[-1])(user) if previous else None

def guard():
    if frappe.session.user in ('Guest','Administrator'):return
    enrolled=ROLE in frappe.get_roles()
    if not enrolled and frappe.db.table_exists('Rehab Patient Access'):
        enrolled=bool(frappe.db.exists('Rehab Patient Access',{'portal_user':frappe.session.user}))
    if not enrolled:return
    request=getattr(frappe.local,'request',None)
    if request and not allowed_request(request.path,(getattr(frappe.local,'form_dict',None) or {}).get('cmd') or ''):
        frappe.throw('患者服务账号仅可使用本人的康复患者服务及登录安全功能。',frappe.PermissionError)

def validate_user(doc,method=None):
    roles={r.role for r in doc.get('roles',[])}
    if ROLE in roles:
        if doc.user_type!='Website User' or roles-{ROLE,'All','Guest','Patient'}:
            frappe.throw('康复患者门户须使用独立的Website User账号，不可混用医护、系统或其他业务角色。')
        if frappe.db.count('Patient',{'user_id':doc.name})>1:frappe.throw('同一患者门户账号不可关联多个患者档案。')

def validate_patient(doc,method=None):
    if not doc.user_id or doc.user_id=='Administrator' or ROLE not in frappe.get_roles(doc.user_id):return
    frappe.db.sql('select name from tabUser where name=%s for update nowait',(doc.user_id,))
    if frappe.db.exists('Patient',{'user_id':doc.user_id,'name':['!=',doc.name or '']}):frappe.throw('专用患者门户账号只能关联唯一的本人档案。')

def no_cache(response,request):
    prefixes=('rehab.live_api.','rehab.live_public.','rehab.live_ingest.','rehab.discipline_api.','rehab.discipline_media.','rehab.assistant_api.','rehab.assistant_patient_api.','rehab.assistant_policy_api.','rehab.analytics_api.','rehab.economics_api.','rehab.patient_portal_api.','rehab.case_note_api.','rehab.patient_visit_api.','rehab.patient_feedback_api.','rehab.patient_center_api.',
              'rehab.assessment_workbench_api.','rehab.assessment_api.','rehab.insurance_api.','rehab.insurance_case_api.',
              'rehab.insurance_coverage_api.','rehab.insurance_posting_api.','rehab.insurance_reservation_api.',
              'rehab.insurance_pricing_api.','rehab.insurance_repricing_api.','rehab.funding_api.','rehab.insurance_history_api.','rehab.insurance_check_api.','rehab.insurance_action_api.',
              'rehab.insurance_audit_api.','rehab.schedule_workbench_api.','rehab.scheduling_api.',
              'rehab.optimizer_workbench_api.','rehab.optimization_api.','rehab.care_workbench_api.','rehab.care_api.','rehab.care_catalog.search_dictionary','rehab.course_workbench_api.','rehab.course_api.','rehab.nursing_workbench_api.','rehab.nursing_api.','rehab.nursing_queries.','rehab.nursing_preferences.','rehab.care_print.','rehab.equipment_workbench_api.','rehab.equipment_api.')
    prefixes += ('rehab.acupoint_review.','rehab.quality_data_api.','rehab.quality_api.','rehab.quality_case_api.','rehab.knowledge_api.','rehab.quality_sx_watch_api.','rehab.consent_api.','rehab.consent_patient_api.','rehab.task_reminder_api.','rehab.alert_api.')
    if request.path in ('/rehab-patient','/rehab-live') or any(p in request.path for p in prefixes) or str((getattr(frappe.local,'form_dict',None) or {}).get('cmd') or '').startswith(prefixes):
        response.headers['Cache-Control']='private, no-store'
        response.headers['Pragma']='no-cache'
        response.headers.add('Vary','Cookie, Authorization')
