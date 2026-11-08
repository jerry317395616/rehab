"""Idempotent installation of Rehab's roles and narrow Healthcare extensions.

No user is assigned a role, no clinical data is created, and no existing workspace
or site setting is replaced. Navigation is shipped as Frappe 17 Sidebar/Dock JSON.
"""

import frappe
from frappe import _


REHAB_ROLES = (
    "Rehab Manager",
    "Rehab Physician",
    "Rehab Clinical Reviewer",
    "Rehab Therapist",
    "Rehab Auditor",
    "Rehab Nurse",
)
DISPLAY_ROLE = 'Rehab Operations Display'

READABLE_MASTERS = ("Patient", "Medical Department", "Therapy Type", "Company", "Patient Assessment Template")


def before_install():
    """Create role targets before the app's DocType permissions are synchronized."""
    ensure_roles()


def after_install():
    setup()


def after_migrate():
    setup()


def setup():
    ensure_roles()
    from rehab.admin_install import setup as admin_setup
    admin_setup()
    from rehab.patient_v7_install import install as patient_workspace_setup
    patient_workspace_setup()
    from rehab.clinical_v8_install import install as clinical_workspace_setup
    clinical_workspace_setup()
    from rehab.treatment_v9_install import install as treatment_workspace_setup
    treatment_workspace_setup()
    from rehab.document_v10_install import install as document_workspace_setup
    document_workspace_setup()
    from rehab.billing_v11_install import install as billing_workspace_setup
    billing_workspace_setup()
    from rehab.operations_v13_install import install as operations_workspace_setup
    operations_workspace_setup()
    from rehab.specialty_v14_install import install as specialty_workspace_setup
    specialty_workspace_setup()
    ensure_order_links()
    from rehab.project_availability import install as ensure_project_availability
    ensure_project_availability()
    from rehab.execution_install import ensure_precision
    ensure_precision()
    from rehab.interruption_install import ensure_indexes
    ensure_indexes()
    from rehab.transfer_install import ensure_indexes as transfer_indexes
    transfer_indexes()
    from rehab.schedule_change_install import ensure_indexes as booking_indexes
    booking_indexes()
    ensure_assessment_scoring()
    ensure_master_permissions()
    ensure_equipment_indexes()
    from rehab.roster_absence import install as install_roster_absence
    install_roster_absence()
    from rehab.patient_search import configure
    configure()


def ensure_equipment_indexes():
    # In particular, native Maintenance Log.asset_name is Read Only rather
    # than Link. Without an asset-prefix index, an RR current-read scan can
    # lock unrelated devices' maintenance rows. Native fields/data/perms stay
    # unchanged; add_index is idempotent by index name.
    for doctype, fields, name in (
        ('Rehab Treatment Hold',['patient','company','status'],'rehab_treatment_hold_scope'),
        ('Rehab Checkin Station',['company','status'],'rehab_kiosk_company'),
        ('Rehab Arrival Pass',['patient','company','treatment_task','status'],'rehab_arrival_task'),
        ('Rehab Visit Code',['patient','company','treatment_task','status'],'rehab_visit_pending'),
        ('Rehab Arrival Pass',['created_by','status'],'rehab_arrival_owner'),
        ('Rehab Checkin Station Event',['reference_doctype','reference_name','creation'],'rehab_kiosk_events'),
        ('Rehab Brand Design',['work','version'],'rehab_brand_versions'),
        ('Rehab Brand Design',['status','name'],'rehab_brand_cleanup'),
        ('Rehab Brand Output',['design','creation'],'rehab_brand_outputs'),
        ('Rehab Brand Event',['design','creation'],'rehab_brand_events'),
        ('Rehab Consent Case',['company','patient','creation'],'rehab_consent_patient'),
        ('Rehab Consent Case',['portal_user','access','status'],'rehab_consent_owner'),
        ('Rehab Consent Signature',['consent_case','party'],'rehab_consent_captures'),
        ('Rehab Consent Event',['consent_case','creation'],'rehab_consent_events'),
        ('Rehab Adapter Proof',['source_doctype','source_name','scope'],'rehab_adapter_source'),
        ('Rehab Followup Command',['actor','creation'],'rehab_followup_actor_commands'),
        ('Rehab Followup Question',['company','department','status','kind'],'rehab_followup_bank_scope'),
        ('Rehab Followup Questionnaire',['company','department','status'],'rehab_followup_forms_scope'),
        ('Rehab Followup Bank Event',['target_doctype','target_name','event_time'],'rehab_followup_bank_history'),
        ('Rehab Demo HIS Entry',['company','patient','encounter_key','occurred_at'],'rehab_demo_ledger_visit'),
        ('Rehab Demo HIS Entry',['company','occurred_at'],'rehab_demo_ledger_period'),
        ("Asset Maintenance Log", ["asset_name", "docstatus", "due_date"], "rehab_equipment_due"),
        ("Asset Repair", ["asset", "docstatus", "repair_status"], "rehab_equipment_repair"),
        ('Sales Invoice Item',['reference_dt','reference_dn','docstatus'],'rehab_actual_charge'),
        ('Sales Invoice Item',['insurance_coverage'],'rehab_insurance_pool'),
        ('Sales Invoice Item',['sales_invoice_item'],'rehab_insurance_origin'),
        ('Sales Invoice',['return_against'],'rehab_insurance_return'),
        ('Rehab Insurance Coverage Link',['coverage'],'rehab_insurance_link'),
        ('Rehab Insurance Reservation',['coverage','status'],'rehab_insurance_held'),
        ('Rehab Funding Control',['company','status','valid_from'],'rehab_funding_control'),
        ('Rehab Funding Binding',['rehab_order','status','valid_from'],'rehab_funding_order'),
        ('Rehab Funding Allocation',['treatment_task','status'],'rehab_funding_actual'),
        ('Rehab Funding Event',['reference_doctype','reference_name'],'rehab_funding_events'),
        ('Rehab Insurance History',['source_kind','source_name','company','patient','creation'],'rehab_insurance_history'),
        ('Rehab Insurance Check',['history_record','company','patient','creation'],'rehab_insurance_checks'),
        ('Rehab Insurance Check Ack',['insurance_check','creation'],'rehab_insurance_check_acks'),
        ('Rehab Insurance Enforcement',['company','status','valid_from'],'rehab_insurance_enforcement'),
        ('Rehab Insurance Action Check',['actor','fingerprint','status'],'rehab_insurance_action_check'),
        ('Rehab Insurance Action Ack',['insurance_check','actor','fingerprint'],'rehab_insurance_action_ack'),
        ('Rehab Insurance Action Use',['source_type','source_name','creation'],'rehab_insurance_action_use'),
        ('Rehab Insurance Audit Access',['insurance_check','creation'],'rehab_insurance_audit_access'),
        ('Rehab Economics Policy',['company','version','status','valid_from'],'rehab_economic_policy'),
        ('Rehab Scheduling Limit',['company','family','version'],'rehab_shared_policy'),
        ('Rehab Scheduling Limit Event',['policy','creation'],'rehab_shared_policy_events'),
        ('Rehab Video Edit',['work','version'],'rehab_video_versions'),
        ('Rehab Video Edit',['status','lease_until'],'rehab_video_claims'),
        ('Rehab Video Edit',['company','status'],'rehab_video_capacity'),
        ('Rehab Video Edit Event',['edit','creation'],'rehab_video_events'),
        ('Rehab Discipline Asset',['storage_key'],'rehab_video_storage'),
        ('Rehab Treatment Task',['patient','company','therapy_type','starts_at'],'rehab_shared_task_dose'),
        ('Therapy Session',['patient','company','therapy_type','start_date'],'rehab_shared_actual_dose'),
        ('Rehab Economics Close',['company','starts_on','ends_on','version'],'rehab_economic_close'),
        ('Rehab AI Policy',['company','version','status','valid_from'],'rehab_ai_policy'),
        ('Rehab AI Session',['created_by','company','modified'],'rehab_ai_sessions'),
        ('Rehab AI Turn',['session','sequence'],'rehab_ai_turns'),
        ('Rehab Discipline Project',['company','status','modified'],'rehab_discipline_project'),
        ('Rehab Discipline Work',['project','status','due_on'],'rehab_discipline_work'),
        ('Rehab Discipline Revision',['work','version'],'rehab_discipline_version'),
        ('Rehab Discipline Asset',['work','status'],'rehab_discipline_assets'),
        ('Rehab Discipline Event',['project','creation'],'rehab_discipline_events'),
        ('Rehab Live Course',['project','starts_at','status'],'rehab_live_courses'),
        ('Rehab Live Grant',['course','user','status','valid_until'],'rehab_live_viewers'),
        ('Rehab Live Segment',['course','sequence'],'rehab_live_segments'),
        ('Rehab Live Event',['course','creation'],'rehab_live_events'),
        ('GL Entry',['company','posting_date','is_cancelled'],'rehab_economic_gl'),
        ('Sales Invoice',['company','docstatus','posting_date'],'rehab_economic_invoice'),
        *[(dt,['patient','company'],'rehab_history_patient_company') for dt in ('Rehab Order','Rehab Treatment Task','Therapy Session','Sales Invoice')],
    ):
        if frappe.db.table_exists(doctype):
            frappe.db.add_index(doctype, fields, name)


def ensure_roles():
    from rehab.kiosk_rules import ROLE as KIOSK_ROLE
    if not frappe.db.exists('Role',KIOSK_ROLE):frappe.get_doc(dict(doctype='Role',role_name=KIOSK_ROLE,desk_access=0)).insert(ignore_permissions=True)
    elif frappe.db.get_value('Role',KIOSK_ROLE,'desk_access'):frappe.throw('签到终端专用角色不得拥有Desk访问权。')
    from rehab.patient_portal_rules import ROLE
    if not frappe.db.exists('Role',ROLE):frappe.get_doc(dict(doctype='Role',role_name=ROLE,desk_access=0)).insert(ignore_permissions=True)
    elif frappe.db.get_value('Role',ROLE,'desk_access'):frappe.throw('康复患者门户角色不得拥有Desk访问权。')
    from rehab.workbench_v15_store import OPS, ASSIGN
    from rehab.staff_project_scope import INTERN
    from rehab.ward_nursing_scope import ROLE as WARD_NURSE
    for role in (*REHAB_ROLES, DISPLAY_ROLE, OPS, ASSIGN, INTERN, WARD_NURSE, "Rehab Workbench Summary"):
        if not frappe.db.exists("Role", role):
            frappe.get_doc(
                {"doctype": "Role", "role_name": role, "desk_access": 1}
            ).insert(ignore_permissions=True)


def ensure_assessment_scoring():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
    from rehab.assessment_profile_rules import NATIVE_FIELD
    dt='Patient Assessment Template';field=frappe.get_meta(dt).get_field(NATIVE_FIELD)
    if field:
        if field.fieldtype!='Code' or field.options!='JSON' or not field.read_only or not field.no_copy:frappe.throw('原生量表的康复评分扩展字段存在冲突，请保留原配置并核对。')
        return
    create_custom_fields({dt:[dict(fieldname=NATIVE_FIELD,label='康复已审核逐项评分',fieldtype='Code',options='JSON',read_only=1,no_copy=1,hidden=1,ignore_xss_filter=1,insert_after='parameters',description='由康复量表规则的独立审核流程维护；不回填旧评估。')]},update=False)


def ensure_order_links():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    custom_fields = {}
    for doctype, insert_after,fieldname,target,label in (
        ("Therapy Session", "patient",'rehab_order','Rehab Order','康复医嘱'),
        ("Therapy Plan", "patient",'rehab_order','Rehab Order','康复医嘱'),
        ("Sales Invoice Item", "item_code",'rehab_order','Rehab Order','康复医嘱'),
        ('Therapy Session','rehab_order','rehab_treatment_task','Rehab Treatment Task','康复治疗任务'),
    ):
        # Fail visibly on an incompatible field instead of changing another app's
        # field type or silently disabling the authorization guard.
        existing = frappe.get_meta(doctype).get_field(fieldname)
        if existing:
            if existing.fieldtype != "Link" or existing.options != target:
                frappe.throw(
                    _("{0}.{1} must be a Link to {2}.").format(doctype,fieldname,target),
                    title=_("Rehab installation conflict"),
                )
            continue
        custom_fields.setdefault(doctype,[]).append(
            {
                "fieldname": fieldname,
                "label": label,
                "fieldtype": "Link",
                "options": target,
                "insert_after": insert_after,
                "no_copy": 1,
                "search_index": 1,
                **({'read_only':1} if fieldname=='rehab_treatment_task' else {}),
                "description": "治疗执行及康复收费前，服务端验证临床确认与 CA 电子签章。",
            }
        )
    if custom_fields:
        create_custom_fields(custom_fields, update=False)


def ensure_master_permissions():
    from frappe.core.doctype.custom_docperm.custom_docperm import update_custom_docperm
    from frappe.permissions import add_permission, get_rights

    for doctype in READABLE_MASTERS:
        # add_permission copies the standard rules before adding a Custom
        # DocPerm; never reset permissions or replace existing site rules.
        existing_roles = {
            permission.role
            for permission in frappe.get_meta(doctype).permissions
            if int(permission.permlevel or 0) == 0
        }
        for role in REHAB_ROLES:
            # Respect even an existing owner-only/customized role rule. Site
            # administrators, not app migrations, decide changes to that rule.
            if role not in existing_roles:
                created_name = add_permission(doctype, role, permlevel=0, ptype="read")
                if created_name:
                    # Frappe 17 defaults Custom DocPerm.export to 1 even when
                    # add_permission is called with ptype="read". Narrow only
                    # the exact newly returned row, including custom rights.
                    # A None return means the rule already exists: leave it alone.
                    forbidden = {
                        right: 0 for right in get_rights(doctype)
                        if right not in ("read", "select")
                    }
                    forbidden["mask"] = 0
                    update_custom_docperm(created_name, forbidden)
        frappe.clear_cache(doctype=doctype)
