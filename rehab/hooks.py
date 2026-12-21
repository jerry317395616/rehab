app_name = "rehab"
app_title = "康复系统"
app_publisher = "Rehabilitation Project"
app_description = "康复医嘱、临床签收与执行计费控制"
app_email = ""
app_license = "Unlicensed"
app_home = "/desk/rehab-home"
website_route_rules = [{"from_route": "/rehab/<path:app_path>", "to_route": "rehab"}]
web_include_js = ['/assets/rehab/js/admin_login_help.js?v=20261106']
after_request = ["rehab.staff_display.after_request","rehab.patient_portal_guard.no_cache","rehab.wechat_service_api.no_cache","rehab.www.rehab.no_cache_response","rehab.admin_v11_audit.record_denied_response"]
before_request = ["rehab.patient_portal_guard.guard","rehab.kiosk_guard.guard","rehab.admin_grants.expire_current_session","rehab.clinical_v8_files.guard","rehab.treatment_v9_files.guard"]
auth_hooks = ["rehab.patient_portal_guard.guard","rehab.kiosk_guard.guard"]
get_website_user_home_page = "rehab.patient_portal_guard.home_page"
rehab_navigation_filters = ["rehab.console_menu.filter_sidebars"]
required_apps = ["frappe", "erpnext", "healthcare"]
app_include_js=['/assets/rehab/js/insurance_action_ui.js?v=booking-20261104','/assets/rehab/js/assistant_widget.js','/assets/rehab/js/task_reminder.js?v=booking-20261104','/assets/rehab/js/clinical_handoff_notice.js?v=20261103','/assets/rehab/js/menu_icons.js?v=20261103']
extend_doctype_class = {
    "Page": ["rehab.specialist_pages.RestrictedRehabPage"],
    'File':['rehab.treatment_v9_files.TreatmentFileMixin','rehab.clinical_v8_files.ClinicalFileMixin','rehab.admin_evidence.AdminFileMixin','rehab.discipline_media.DisciplineFileMixin'],
    'Rehab Clinical Record':['rehab.insurance_action_gate.InsuranceActionAtomicMixin'],
    'Rehab Nursing Task':['rehab.insurance_action_gate.InsuranceActionAtomicMixin'],
    'Sales Invoice':['rehab.insurance_action_gate.InsuranceActionAtomicMixin','rehab.funding_guard.FundingAtomicMixin','rehab.insurance_posting.InvoicePostingMixin'],
    'Therapy Session':['rehab.insurance_action_gate.InsuranceActionAtomicMixin','rehab.funding_guard.FundingAtomicMixin'],
    'Therapy Plan':['rehab.scheduling_writes.ConfirmedPlanCounterMixin'],
    'Rehab Order':['rehab.insurance_action_gate.InsuranceActionAtomicMixin','rehab.funding_guard.FundingAtomicMixin'],
    'Patient Insurance Coverage':['rehab.insurance_posting.CoveragePostingMixin'],
    'Rehab Treatment Task':['rehab.insurance_action_gate.InsuranceActionAtomicMixin','rehab.insurance_reservation.TaskReservationMixin'],
}

add_to_apps_screen = [{
    "name": app_name,
    "title": app_title,
    "logo": "/assets/rehab/images/rehab.svg",
    "route": app_home,
    "has_permission": "rehab.patient_v7_api.has_app_permission",
}]

before_install = "rehab.install.before_install"
before_migrate = "rehab.install.ensure_roles"
after_install = "rehab.install.after_install"
after_migrate = "rehab.install.after_migrate"
extend_bootinfo = "rehab.navigation.add_report_defaults"

doctype_js = {name: "public/js/care_forms.js" for name in (
    "Rehab Clinical Template", "Rehab Acupoint", "Rehab Clinical Record", "Rehab Nursing Task","Rehab Care Course","Rehab Course Evaluation")}
doctype_list_js = {"Rehab Acupoint": "public/js/acupoint_import.js"}
doctype_js.update({'Rehab Followup '+name:'public/js/followup_forms.js' for name in ('Plan','Task','Record','Template','Revision','Event')})
doctype_js.update({name: 'public/js/alert_forms.js' for name in ('Rehab Alert Rule', 'Rehab Alert', 'Rehab Alert Event')})
doctype_js.update({name: 'public/js/knowledge_forms.js' for name in ('Rehab Knowledge Article','Rehab Knowledge Media','Rehab Knowledge Event')})
doctype_js.update({name: 'public/js/protocol_forms.js' for name in ('Rehab Protocol', 'Rehab Protocol Use', 'Rehab Protocol Event')})
doctype_js.update({name: "public/js/project_availability.js" for name in ("Therapy Plan", "Therapy Plan Template")})
doctype_js.update({name: 'public/js/screening_forms.js' for name in ('Rehab Screening Rule', 'Rehab Screening Case', 'Rehab Screening Event', 'Rehab Screening Batch')})
doctype_js.update({name:'public/js/analysis_forms.js' for name in ('Rehab Screening Census','Rehab Quality Report','Rehab Quality Event','Rehab Quality Source Check')})
doctype_js.update({name:'public/js/quality_case_forms.js' for name in ('Rehab Quality Case','Rehab Quality Case Event')})
doctype_js.update({name:'public/js/quality_data_forms.js' for name in ('Rehab Quality Resource Ledger','Rehab Quality Dataset','Rehab Quality Data Event')})
doctype_js.update({name:'public/js/insurance_action_forms.js' for name in ('Therapy Session','Sales Invoice')})

override_whitelisted_methods = {
    "frappe.apps.get_apps": "rehab.console.navigation.get_apps",
    "frappe.desk.page.setup_wizard.setup_wizard.initialize_system_settings_and_user":
        "rehab.setup_wizard.initialize_system_settings_and_user",
    "frappe.desk.page.setup_wizard.setup_wizard.setup_complete":
        "rehab.setup_wizard.setup_complete",
    "healthcare.healthcare.page.patient_progress.patient_progress.get_therapy_sessions_distribution_data":
        "rehab.compat.patient_progress.get_therapy_sessions_distribution_data",
}

permission_query_conditions = {
    **{name:'rehab.clinical_v8_models.no_query' for name in ('Rehab Clinical Workspace','Rehab Clinical Workspace Event','Rehab Clinical Workspace Operation')},
    **{name:'rehab.admin_models.no_query' for name in ('Rehab Admin Record','Rehab Admin Event','Rehab Admin Command')},
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Transfer Request','Rehab Transfer Decision','Rehab Handoff Notice')},
    'Rehab Handoff Routing':'rehab.handoff_routing.query',
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Interruption Handoff','Rehab Interruption Event')},
    'Rehab Execution Draft':'rehab.insurance_sources.no_generic_query',
    'Rehab Treatment Hold':'rehab.insurance_sources.no_generic_query',
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Case Note','Rehab Case Note Event','Rehab Physician Note')},
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Quality Auto Batch','Rehab Quality Auto Evidence')},
    'Rehab Quality Watch Run':'rehab.insurance_sources.no_generic_query',
    'Rehab Quality Regional Watch Run':'rehab.insurance_sources.no_generic_query',
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Consent Template','Rehab Consent Case','Rehab Consent Signature','Rehab Consent Event')},
    'Rehab Assignment Rule': 'rehab.insurance_sources.no_generic_query',
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Live Course','Rehab Live Grant','Rehab Live Segment','Rehab Live Event')},
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Discipline Project','Rehab Discipline Work','Rehab Discipline Revision','Rehab Discipline Asset','Rehab Discipline Event')},
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab AI Policy','Rehab AI Session','Rehab AI Turn','Rehab AI Event')},
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Economics Policy','Rehab Economics Close','Rehab Economics Event')},
    'Rehab Insurance Audit Access':'rehab.insurance_sources.no_generic_query',
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Insurance Enforcement','Rehab Insurance Action Check','Rehab Insurance Action Ack','Rehab Insurance Action Use')},
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Insurance Check','Rehab Insurance Check Ack')},
    'Rehab Insurance History':'rehab.insurance_sources.no_generic_query',
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Funding Control','Rehab Funding Binding','Rehab Funding Allocation','Rehab Funding Event')},
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Insurance Reservation','Rehab Insurance Reservation Event','Rehab Insurance Repricing')},
    'Rehab Insurance Posting':'rehab.insurance_sources.no_generic_query',
    'Rehab Insurance Coverage Link':'rehab.insurance_sources.no_generic_query',
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Insurance Scope','Rehab Insurance Case')},
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Insurance Policy','Rehab Insurance Credential','Rehab Insurance Event')},
    'Rehab Visit Code':'rehab.patient_service_permissions.code_query',
    'Rehab Visit Checkin':'rehab.patient_service_permissions.checkin_query',
    'Rehab Feedback Form':'rehab.patient_service_permissions.form_query',
    'Rehab Feedback Response':'rehab.patient_service_permissions.response_query',
    'Rehab Patient Service Event':'rehab.patient_service_permissions.event_query',
    'Rehab Patient Access':'rehab.patient_portal_permissions.access_query',
    'Rehab Patient Access Event':'rehab.patient_portal_permissions.event_query',
    'Rehab Patient Message':'rehab.patient_portal_permissions.message_query',
    'Rehab Patient Contact Change':'rehab.patient_portal_permissions.contact_query',
    'Rehab Patient Identity Recovery':'rehab.insurance_sources.no_generic_query',
    'Rehab Quality Resource Ledger':'rehab.quality_data_permissions.resource_query',
    'Rehab Quality Dataset':'rehab.quality_data_permissions.dataset_query',
    'Rehab Quality Data Event':'rehab.quality_data_permissions.event_query',
    'Rehab Quality Case':'rehab.quality_case_permissions.query',
    'Rehab Quality Case Event':'rehab.quality_case_permissions.event_query',
    'Rehab Screening Census':'rehab.census_permissions.query',
    'Rehab Quality Report':'rehab.quality_permissions.query',
    'Rehab Quality Event':'rehab.quality_permissions.event_query',
    'Rehab Quality Source Check':'rehab.quality_permissions.check_query',
    **{'Rehab Screening '+name:'rehab.screening_permissions.'+method for name,method in (('Rule','rule_query'),('Case','case_query'),('Event','event_query'),('Batch','batch_query'))},
    'Rehab Protocol': 'rehab.protocol_permissions.query',
    'Rehab Protocol Use': 'rehab.protocol_permissions.use_query',
    'Rehab Protocol Event': 'rehab.protocol_permissions.event_query',
    'File':'rehab.clinical_v8_files.query',
    'Rehab Knowledge Article':'rehab.knowledge_permissions.article_query',
    'Rehab Knowledge Media':'rehab.knowledge_permissions.media_query',
    'Rehab Knowledge Event':'rehab.knowledge_permissions.event_query',
    'Rehab Patient Education':'rehab.education_permissions.assignment_query',
    'Rehab Education Consent':'rehab.education_permissions.consent_query',
    'Rehab Education Event':'rehab.education_permissions.event_query',
    'Rehab Alert Rule': 'rehab.alert_permissions.rule_query',
    'Rehab Alert': 'rehab.alert_permissions.alert_query',
    'Rehab Alert Event': 'rehab.alert_permissions.event_query',
    **{name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Alert Delivery Binding','Rehab Alert Delivery','Rehab Alert Delivery Event')},
    **{'Rehab Followup '+name:'rehab.followup_permissions.'+method for name,method in (
        ('Plan','plan_query'),('Task','task_query'),('Template','template_query'),('Record','record_query'),('Revision','revision_query'),('Event','event_query'))},
    **{name:'rehab.display_scope.native_query' for name in ('Patient','Company','Asset','Therapy Session','Patient Appointment','Clinical Note','Inpatient Record','Healthcare Service Unit')},
    'Rehab Scheduling Run':'rehab.optimization_permissions.query',
    'Rehab Display Scope':'rehab.display_scope.query',
    'Rehab Therapy Team': 'rehab.team_catalog.query',
    'Rehab Treatment Area': 'rehab.planning_masters.query',
    **{name: "rehab.equipment_api.query" for name in ("Rehab Equipment Plan", "Rehab Equipment Inspection", "Rehab Equipment Hold", "Rehab Equipment Event")},
    "Rehab Care Course":"rehab.course_api.course_query",
    "Rehab Course Evaluation":"rehab.course_api.evaluation_query",
    "Rehab Course Event":"rehab.course_api.event_query",
    "Rehab Clinical Record": "rehab.care_api.record_query",
    "Rehab Nursing Task": "rehab.nursing_api.task_query",
    "Rehab Nursing Event": "rehab.nursing_api.event_query",
    "Rehab Treatment Task": "rehab.scheduling_api.task_query",
    "Rehab Treatment Event": "rehab.scheduling_api.event_query",
    "Rehab Assessment Task": "rehab.assessment_api.task_query",
    "Rehab Order": "rehab.permissions.order_query",
    "Rehab Order Event": "rehab.permissions.event_query",
}
has_permission = {
    **{name:'rehab.clinical_v8_models.permission' for name in ('Rehab Clinical Workspace','Rehab Clinical Workspace Event','Rehab Clinical Workspace Operation')},
    **{name:'rehab.admin_models.no_permission' for name in ('Rehab Admin Record','Rehab Admin Event','Rehab Admin Command')},
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Transfer Request','Rehab Transfer Decision','Rehab Handoff Notice')},
    'Rehab Handoff Routing':'rehab.handoff_routing.permission',
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Interruption Handoff','Rehab Interruption Event')},
    'Rehab Execution Draft':'rehab.insurance_sources.no_generic_permission',
    'Rehab Treatment Hold':'rehab.insurance_sources.no_generic_permission',
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Case Note','Rehab Case Note Event','Rehab Physician Note')},
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Quality Auto Batch','Rehab Quality Auto Evidence')},
    'Rehab Quality Watch Run':'rehab.insurance_sources.no_generic_permission',
    'Rehab Quality Regional Watch Run':'rehab.insurance_sources.no_generic_permission',
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Alert Delivery Binding','Rehab Alert Delivery','Rehab Alert Delivery Event')},
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Consent Template','Rehab Consent Case','Rehab Consent Signature','Rehab Consent Event')},
    'Rehab Assignment Rule': 'rehab.insurance_sources.no_generic_permission',
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Live Course','Rehab Live Grant','Rehab Live Segment','Rehab Live Event')},
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Discipline Project','Rehab Discipline Work','Rehab Discipline Revision','Rehab Discipline Asset','Rehab Discipline Event')},
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab AI Policy','Rehab AI Session','Rehab AI Turn','Rehab AI Event')},
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Economics Policy','Rehab Economics Close','Rehab Economics Event')},
    'Rehab Insurance Audit Access':'rehab.insurance_sources.no_generic_permission',
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Insurance Enforcement','Rehab Insurance Action Check','Rehab Insurance Action Ack','Rehab Insurance Action Use')},
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Insurance Check','Rehab Insurance Check Ack')},
    'Rehab Insurance History':'rehab.insurance_sources.no_generic_permission',
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Funding Control','Rehab Funding Binding','Rehab Funding Allocation','Rehab Funding Event')},
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Insurance Reservation','Rehab Insurance Reservation Event','Rehab Insurance Repricing')},
    'Rehab Insurance Posting':'rehab.insurance_sources.no_generic_permission',
    'Rehab Insurance Coverage Link':'rehab.insurance_sources.no_generic_permission',
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Insurance Scope','Rehab Insurance Case')},
    **{name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Insurance Policy','Rehab Insurance Credential','Rehab Insurance Event')},
    **{name:'rehab.patient_service_permissions.permission' for name in ('Rehab Visit Code','Rehab Visit Checkin','Rehab Feedback Form','Rehab Feedback Response','Rehab Patient Service Event')},
    **{name:'rehab.patient_portal_permissions.permission' for name in ('Rehab Patient Access','Rehab Patient Access Event','Rehab Patient Message','Rehab Patient Contact Change')},
    'Rehab Patient Identity Recovery':'rehab.insurance_sources.no_generic_permission',
    **{name:'rehab.quality_data_permissions.permission' for name in ('Rehab Quality Resource Ledger','Rehab Quality Dataset','Rehab Quality Data Event')},
    'Rehab Quality Case':'rehab.quality_case_permissions.permission',
    'Rehab Quality Case Event':'rehab.quality_case_permissions.permission',
    'Rehab Screening Census':'rehab.census_permissions.permission',
    **{'Rehab Quality '+name:'rehab.quality_permissions.permission' for name in ('Report','Event','Source Check')},
    **{'Rehab Screening '+name:'rehab.screening_permissions.permission' for name in ('Rule','Case','Event','Batch')},
    **{name: 'rehab.protocol_permissions.permission' for name in ('Rehab Protocol', 'Rehab Protocol Use', 'Rehab Protocol Event')},
    'File':'rehab.clinical_v8_files.permission',
    **{name:'rehab.knowledge_permissions.permission' for name in ('Rehab Knowledge Article','Rehab Knowledge Media','Rehab Knowledge Event')},
    **{name:'rehab.education_permissions.permission' for name in ('Rehab Patient Education','Rehab Education Consent','Rehab Education Event')},
    **{name: 'rehab.alert_permissions.permission' for name in ('Rehab Alert Rule', 'Rehab Alert', 'Rehab Alert Event')},
    **{'Rehab Followup '+name:'rehab.followup_permissions.permission' for name in ('Plan','Task','Template','Record','Revision','Event')},
    **{name:'rehab.display_scope.native_permission' for name in ('Patient','Company','Asset','Therapy Session','Patient Appointment','Clinical Note','Inpatient Record','Healthcare Service Unit')},
    'Rehab Scheduling Run':'rehab.optimization_permissions.permission',
    'Rehab Display Scope':'rehab.display_scope.permission',
    'Rehab Therapy Team': 'rehab.team_catalog.permission',
    'Rehab Treatment Area': 'rehab.planning_masters.permission',
    **{name: "rehab.equipment_api.permission" for name in ("Rehab Equipment Plan", "Rehab Equipment Inspection", "Rehab Equipment Hold", "Rehab Equipment Event")},
    "Rehab Care Course":"rehab.course_api.course_permission",
    "Rehab Course Evaluation":"rehab.course_api.child_permission",
    "Rehab Course Event":"rehab.course_api.child_permission",
    "Rehab Clinical Record": "rehab.care_api.record_permission",
    "Rehab Nursing Task": "rehab.nursing_api.task_permission",
    "Rehab Nursing Event": "rehab.nursing_api.event_permission",
    "Rehab Treatment Task": "rehab.scheduling_api.task_permission",
    "Rehab Treatment Event": "rehab.scheduling_api.event_permission",
    "Rehab Assessment Task": "rehab.assessment_api.task_permission",
    "Rehab Order": "rehab.permissions.order_permission",
    "Rehab Order Event": "rehab.permissions.event_permission",
}

scheduler_events = {'cron': {'* * * * *': ['rehab.alert_api.tick','rehab.screening_api.tick','rehab.alert_delivery_api.tick','rehab.wecom_delivery.tick','rehab.wechat_service_api.tick','rehab.quality_auto_api.tick'], '0 3 * * *': ['rehab.quality_watch_api.tick'], '15 3 * * *': ['rehab.quality_sx_watch_api.tick'], '30 3 * * *': ['rehab.quality_national_watch_api.tick']}}

doc_events = {
    'Rehab Clinical Record':{'validate':'rehab.insurance_action_gate.gate','before_submit':'rehab.insurance_action_gate.gate',
        'on_submit':'rehab.alert_immediate.enqueue_committed'},
    'Rehab Course Evaluation':{'on_submit':'rehab.alert_immediate.enqueue_committed'},
    'Rehab Followup Record':{'on_update':'rehab.alert_immediate.enqueue_committed'},
    'Rehab Followup Task':{'on_update':'rehab.task_reminder_events.changed'},
    'Rehab Screening Case':{'on_update':'rehab.task_reminder_events.changed'},
    'Inpatient Record':{'on_update':['rehab.screening_fast.changed','rehab.discharge_events.changed'],
        'on_submit':'rehab.discharge_events.changed','on_cancel':'rehab.discharge_events.changed',
        'on_update_after_submit':'rehab.discharge_events.changed'},
    'Vital Signs':{event:'rehab.screening_fast.changed' for event in ('on_update','on_submit','on_cancel','on_update_after_submit')},
    'Rehab Nursing Task':{'validate':'rehab.insurance_action_gate.gate','on_update':'rehab.task_reminder_events.changed'},
    'Rehab Treatment Task':{'validate':'rehab.insurance_action_gate.gate','before_save':'rehab.insurance_reservation.task_change',
        'on_update':'rehab.task_reminder_events.changed'},
    'Rehab Assessment Task':{event:'rehab.task_reminder_events.changed' for event in ('on_update','on_submit','on_cancel','on_update_after_submit')},
    'Patient Insurance Coverage':{'before_cancel':'rehab.insurance_reservation.protect_pool'},
    'User':{'before_validate':'rehab.setup_wizard.prepare_staff_roles',
        'validate':['rehab.patient_portal_guard.validate_user','rehab.kiosk_guard.validate_user']},
    'Patient':{'validate':['rehab.patient_portal_guard.validate_patient','rehab.kiosk_guard.validate_patient','rehab.patient_search.populate'],
        'after_insert':['rehab.patient_search.update_index','rehab.patient_mpi_api.patient_created'],
        'before_rename':'rehab.patient_mpi_api.protect_patient','on_trash':'rehab.patient_mpi_api.protect_patient',
        'on_update':['rehab.patient_search.update_index','rehab.screening_fast.changed']},
    'Rehab Order': {'validate': ['rehab.protocol_api.validate_order_provenance','rehab.funding_guard.order_gate','rehab.insurance_action_gate.gate']},
    'File':{event:'rehab.discipline_media.file_guard' for event in ('before_insert','before_validate','on_trash','before_rename','before_discard')},
    'Patient Appointment':{'before_validate':'rehab.native_calendar.lock_native_people','validate':'rehab.native_calendar.validate_native_appointment',
        'on_trash':'rehab.appointment_link.retain_native_appointment','before_rename':'rehab.appointment_link.retain_native_appointment'},
    'Healthcare Service Unit':{'before_validate':'rehab.service_unit_capacity.lock_native_unit','validate':'rehab.service_unit_capacity.validate_native_unit'},
    **{name: {event: "rehab.equipment_availability.lock_native_resources" for event in
        ("before_validate", "before_submit", "before_cancel", "before_update_after_submit", "on_trash", "before_rename", "before_discard")}
        for name in ("Asset", "Asset Repair", "Asset Maintenance", "Asset Maintenance Log", "Asset Movement")},
    "DocShare": {"validate": "rehab.permissions.validate_share"},
    "Therapy Session": {
        "before_insert": ["rehab.guards.validate_therapy_session", "rehab.cross_order_runtime.session_gate", "rehab.scheduling_api.validate_native_reservations", "rehab.care_api.validate_native_clinical_form", "rehab.insurance_reservation.session_gate"],
        "validate": ["rehab.guards.validate_therapy_session", "rehab.cross_order_runtime.session_gate", "rehab.scheduling_api.protect_completed_session", "rehab.scheduling_api.validate_native_reservations", "rehab.care_api.validate_native_clinical_form", "rehab.insurance_reservation.session_gate",'rehab.insurance_action_gate.gate'],
        "before_cancel": "rehab.scheduling_api.protect_completed_session",
        "before_update_after_submit": "rehab.scheduling_api.protect_completed_session",
        "on_trash": "rehab.scheduling_api.protect_completed_session",
        "before_rename": "rehab.scheduling_api.protect_completed_session",
        "before_submit": ["rehab.guards.validate_therapy_session", "rehab.cross_order_runtime.session_gate", "rehab.scheduling_api.validate_native_reservations", "rehab.care_api.validate_native_clinical_form", "rehab.insurance_reservation.session_gate",'rehab.insurance_action_gate.gate'],
    },
    "Journal Entry": {"before_validate":"rehab.billing_returns.classify_native_insurance_credit"},
    "Sales Invoice": {
        "before_validate": ["rehab.billing_returns.normalize_original_insurance","rehab.insurance_pricing.prepare_return_prices"],
        "validate": ["rehab.guards.validate_sales_invoice","rehab.funding_guard.invoice_gate","rehab.billing_returns.calculate_return_totals","rehab.insurance_pricing.canonical_money","rehab.insurance_pricing.validate_reserved_prices",'rehab.insurance_action_gate.gate','rehab.execution_document_gate.invoice_gate'],
        "before_submit": ["rehab.guards.validate_sales_invoice","rehab.funding_guard.invoice_gate","rehab.billing_returns.prepare_native_return",'rehab.insurance_action_gate.gate','rehab.execution_document_gate.invoice_gate'],
        "on_submit": "rehab.billing_returns.refresh_native_return_markers",
        "on_cancel": "rehab.billing_returns.refresh_native_return_markers",
    },
}


# Public-source candidates remain scoped and append-only.
permission_query_conditions.update({'Rehab Quality Candidate':'rehab.quality_discovery_permissions.candidate_query','Rehab Quality Candidate Review':'rehab.quality_discovery_permissions.review_query'})
has_permission.update({name:'rehab.quality_discovery_permissions.permission' for name in ('Rehab Quality Candidate','Rehab Quality Candidate Review')})
doctype_js.update({name:'public/js/analysis_forms.js' for name in ('Rehab Quality Candidate','Rehab Quality Candidate Review')})

permission_query_conditions.update({'Rehab Quality Catalog Version':'rehab.quality_version_permissions.query','Rehab Quality Catalog Event':'rehab.quality_version_permissions.event_query'})
has_permission.update({name:'rehab.quality_version_permissions.permission' for name in ('Rehab Quality Catalog Version','Rehab Quality Catalog Event')})
doctype_js.update({name:'public/js/analysis_forms.js' for name in ('Rehab Quality Catalog Version','Rehab Quality Catalog Event')})

permission_query_conditions.update({'Rehab Quality Operand Mapping':'rehab.quality_mapping_permissions.query','Rehab Quality Operand Mapping Event':'rehab.quality_mapping_permissions.event_query'})
has_permission.update({name:'rehab.quality_mapping_permissions.permission' for name in ('Rehab Quality Operand Mapping','Rehab Quality Operand Mapping Event')})
doctype_js.update({name:'public/js/analysis_forms.js' for name in ('Rehab Quality Operand Mapping','Rehab Quality Operand Mapping Event')})

permission_query_conditions.update({'Rehab Quality Exchange Format':'rehab.quality_exchange_permissions.query','Rehab Quality Exchange Event':'rehab.quality_exchange_permissions.event_query','Rehab Quality Exchange Package':'rehab.quality_exchange_permissions.package_query'})
has_permission.update({name:'rehab.quality_exchange_permissions.permission' for name in ('Rehab Quality Exchange Format','Rehab Quality Exchange Event','Rehab Quality Exchange Package')})
doctype_js.update({name:'public/js/quality_exchange_forms.js' for name in ('Rehab Quality Exchange Format','Rehab Quality Exchange Event','Rehab Quality Exchange Package')})
permission_query_conditions.update({'Rehab Quality Review Inventory':'rehab.quality_inventory_permissions.query','Rehab Quality Review Inventory Event':'rehab.quality_inventory_permissions.event_query'})
has_permission.update({name:'rehab.quality_inventory_permissions.permission' for name in ('Rehab Quality Review Inventory','Rehab Quality Review Inventory Event')})
doctype_js.update({name:'public/js/quality_inventory_forms.js' for name in ('Rehab Quality Review Inventory','Rehab Quality Review Inventory Event')})

permission_query_conditions.update({'Rehab Quality Diagnosis Map':'rehab.quality_diagnosis_permissions.query','Rehab Quality Diagnosis Event':'rehab.quality_diagnosis_permissions.event_query'})
has_permission.update({name:'rehab.quality_diagnosis_permissions.permission' for name in ('Rehab Quality Diagnosis Map','Rehab Quality Diagnosis Event')})
doctype_js.update({name:'public/js/quality_diagnosis_forms.js' for name in ('Rehab Quality Diagnosis Map','Rehab Quality Diagnosis Event')})

permission_query_conditions.update({'Rehab Quality Scale Map':'rehab.quality_scale_permissions.query','Rehab Quality Scale Event':'rehab.quality_scale_permissions.event_query'})
has_permission.update({name:'rehab.quality_scale_permissions.permission' for name in ('Rehab Quality Scale Map','Rehab Quality Scale Event')})
permission_query_conditions.update({name:'rehab.insurance_sources.no_generic_query' for name in ('Rehab Assessment Profile','Rehab Assessment Profile Event')})
has_permission.update({name:'rehab.insurance_sources.no_generic_permission' for name in ('Rehab Assessment Profile','Rehab Assessment Profile Event')})
permission_query_conditions['Rehab Assessment Report Event']='rehab.insurance_sources.no_generic_query'
has_permission['Rehab Assessment Report Event']='rehab.insurance_sources.no_generic_permission'
permission_query_conditions['Rehab Patient Message Receipt']='rehab.insurance_sources.no_generic_query'
has_permission['Rehab Patient Message Receipt']='rehab.insurance_sources.no_generic_permission'
permission_query_conditions['Rehab Alert Provider Receipt']='rehab.insurance_sources.no_generic_query'
permission_query_conditions['Rehab Workbench Entry']='rehab.insurance_sources.no_generic_query'
has_permission['Rehab Alert Provider Receipt']='rehab.insurance_sources.no_generic_permission'
for _limit_type in ('Rehab Scheduling Limit','Rehab Scheduling Limit Event'):
    permission_query_conditions[_limit_type]='rehab.insurance_sources.no_generic_query'
    has_permission[_limit_type]='rehab.insurance_sources.no_generic_permission'
doc_events['Therapy Type']={'before_rename':'rehab.cross_order_policies.protect_type','on_trash':'rehab.cross_order_policies.protect_type',
                            'validate':'rehab.project_availability.protect_flag'}
for name in ("Therapy Plan", "Therapy Plan Template"):
    doc_events.setdefault(name, {})["validate"] = "rehab.project_availability.validate_native_package"
doc_events['Patient Assessment Template']={'before_validate':'rehab.assessment_profile_sources.native_guard','before_rename':'rehab.assessment_profile_sources.prevent_template_rename'}
doctype_js.update({name:'public/js/quality_scale_forms.js' for name in ('Rehab Quality Scale Map','Rehab Quality Scale Event')})

permission_query_conditions['Rehab Quality Case Batch']='rehab.quality_case_batch_permissions.query'
has_permission['Rehab Quality Case Batch']='rehab.quality_case_batch_permissions.permission'
doctype_js['Rehab Quality Case Batch']='public/js/quality_case_batch_forms.js'
permission_query_conditions['Rehab Encounter Reference']='rehab.insurance_sources.no_generic_query'
has_permission['Rehab Encounter Reference']='rehab.insurance_sources.no_generic_permission'
permission_query_conditions['Rehab Screening Validation']='rehab.insurance_sources.no_generic_query'
has_permission['Rehab Screening Validation']='rehab.insurance_sources.no_generic_permission'
permission_query_conditions['Rehab Knowledge Import Batch']='rehab.insurance_sources.no_generic_query'
has_permission['Rehab Knowledge Import Batch']='rehab.insurance_sources.no_generic_permission'

for _video_type in ('Rehab Video Edit','Rehab Video Edit Event'):
    permission_query_conditions[_video_type]='rehab.insurance_sources.no_generic_query'
    has_permission[_video_type]='rehab.insurance_sources.no_generic_permission'

for _brand_type in ('Rehab Brand Design','Rehab Brand Event','Rehab Brand Output'):
    permission_query_conditions[_brand_type]='rehab.insurance_sources.no_generic_query'
    has_permission[_brand_type]='rehab.insurance_sources.no_generic_permission'
scheduler_events['cron']['* * * * *'].append('rehab.video_worker.tick')
scheduler_events['cron']['* * * * *'].append('rehab.handoff_routing.tick')
scheduler_events['cron']['* * * * *'].append('rehab.brand_recovery.tick')
scheduler_events['cron']['* * * * *'].append('rehab.clinical_v8_activation.tick')
for _kiosk_type in ('Rehab Checkin Station','Rehab Arrival Pass','Rehab Checkin Station Event'):
    permission_query_conditions[_kiosk_type]='rehab.insurance_sources.no_generic_query'
    has_permission[_kiosk_type]='rehab.insurance_sources.no_generic_permission'

# MPI identities and requests are only reachable through source-authorized APIs.
for _mpi_doctype in ('Rehab MPI Identity','Rehab MPI Merge Request','Rehab MPI Event'):
    permission_query_conditions[_mpi_doctype]='rehab.insurance_sources.no_generic_query'
    has_permission[_mpi_doctype]='rehab.insurance_sources.no_generic_permission'

# Home training is accessible only through patient- and encounter-scoped APIs.
for _home_doctype in ('Rehab Home Training Plan','Rehab Home Training Record','Rehab Home Training Event'):
    permission_query_conditions[_home_doctype]='rehab.insurance_sources.no_generic_query'
    has_permission[_home_doctype]='rehab.insurance_sources.no_generic_permission'

# Department entry records are available only through visit-authorized APIs.
permission_query_conditions['Rehab Department Entry']='rehab.insurance_sources.no_generic_query'
has_permission['Rehab Department Entry']='rehab.insurance_sources.no_generic_permission'

# Referral documents are only readable through source- and participant-checked APIs.
for _referral_doctype in ('Rehab Referral','Rehab Referral Event'):
    permission_query_conditions[_referral_doctype]='rehab.insurance_sources.no_generic_query'
    has_permission[_referral_doctype]='rehab.insurance_sources.no_generic_permission'

permission_query_conditions['Rehab Screening Notice']='rehab.insurance_sources.no_generic_query'
has_permission['Rehab Screening Notice']='rehab.insurance_sources.no_generic_permission'
for _booking_type in ('Rehab Treatment Booking','Rehab Schedule Change','Rehab Schedule Notice'):
    permission_query_conditions[_booking_type]='rehab.insurance_sources.no_generic_query'
    has_permission[_booking_type]='rehab.insurance_sources.no_generic_permission'
for _geriatric_doctype in ('Rehab Geriatric Assessment','Rehab Geriatric Assessment Event'):
    permission_query_conditions[_geriatric_doctype]='rehab.insurance_sources.no_generic_query'
    has_permission[_geriatric_doctype]='rehab.insurance_sources.no_generic_permission'

for _outpatient_screening_doctype in ('Rehab Outpatient Screening Case','Rehab Outpatient Screening Event'):
    permission_query_conditions[_outpatient_screening_doctype]='rehab.insurance_sources.no_generic_query'
    has_permission[_outpatient_screening_doctype]='rehab.insurance_sources.no_generic_permission'

permission_query_conditions['Rehab Patient Operation']='rehab.insurance_sources.no_generic_query'
has_permission['Rehab Patient Operation']='rehab.insurance_sources.no_generic_permission'
notification_skip_email_types=['Rehab Patient Care Notice']
notification_self_notify_types=['Rehab Patient Care Notice']

for _treatment_type in ("Rehab Treatment Workspace","Rehab Treatment Workspace Event","Rehab Treatment Workspace Operation"):
    permission_query_conditions[_treatment_type]="rehab.treatment_v9_models.no_query"
    has_permission[_treatment_type]="rehab.treatment_v9_models.permission"
permission_query_conditions["File"]="rehab.treatment_v9_files.query"
has_permission["File"]="rehab.treatment_v9_files.permission"
for _arrival_delegation_type in ("Rehab Arrival Delegation", "Rehab Arrival Delegation Event"):
    permission_query_conditions[_arrival_delegation_type]="rehab.treatment_v9_patient_models.no_query"
    has_permission[_arrival_delegation_type]="rehab.treatment_v9_patient_models.permission"

for _document_type in ('Rehab Document Workspace','Rehab Document Workspace Event','Rehab Document Workspace Operation'):
    permission_query_conditions[_document_type]='rehab.document_v10_models.no_query'
    has_permission[_document_type]='rehab.document_v10_models.permission'
extend_doctype_class['File'].insert(0,'rehab.document_v10_files.DocumentFileMixin')
permission_query_conditions['File']='rehab.document_v10_files.query'
has_permission['File']='rehab.document_v10_files.permission'
before_request.append('rehab.document_v10_files.guard')
scheduler_events['cron']['* * * * *'].append('rehab.document_v10_metrics.activate_due_rules')

for _billing_type in ('Rehab Billing Workspace','Rehab Billing Workspace Event','Rehab Billing Workspace Operation'):
    permission_query_conditions[_billing_type]='rehab.billing_v11_models.no_query'
    has_permission[_billing_type]='rehab.billing_v11_models.permission'
extend_doctype_class['File'].insert(0,'rehab.billing_v11_files.BillingFileMixin')
permission_query_conditions['File']='rehab.billing_v11_files.query'
has_permission['File']='rehab.billing_v11_files.permission'
before_request.append('rehab.billing_v11_files.guard')
scheduler_events['cron']['* * * * *'].append('rehab.billing_v11_provider.recover_prepared')

on_session_creation = ['rehab.session_init.mark_new_session']
before_request.append('rehab.session_init.initialize_csrf')
after_request.append('rehab.session_init.initialize_csrf')

permission_query_conditions['Rehab Adapter Proof']='rehab.adapter_proof_models.no_query'
has_permission['Rehab Adapter Proof']='rehab.adapter_proof_models.no_permission'
permission_query_conditions['Rehab Demo HIS Entry']='rehab.adapter_proof_models.no_query'
has_permission['Rehab Demo HIS Entry']='rehab.adapter_proof_models.no_permission'
permission_query_conditions['Rehab Followup Command']='rehab.adapter_proof_models.no_query'
has_permission['Rehab Followup Command']='rehab.adapter_proof_models.no_permission'
permission_query_conditions.update({
    'Rehab Followup Question':'rehab.followup_bank_permissions.question_query',
    'Rehab Followup Questionnaire':'rehab.followup_bank_permissions.questionnaire_query',
    'Rehab Followup Bank Event':'rehab.followup_bank_permissions.event_query',
    **{name:'rehab.adapter_proof_models.no_query' for name in ('Rehab Followup Disease','Rehab Followup Questionnaire Item')},
})
has_permission.update({
    **{name:'rehab.followup_bank_permissions.permission' for name in ('Rehab Followup Question','Rehab Followup Questionnaire','Rehab Followup Bank Event')},
    **{name:'rehab.adapter_proof_models.no_permission' for name in ('Rehab Followup Disease','Rehab Followup Questionnaire Item')},
})

for _operations_type in ('Rehab Operations Workspace', 'Rehab Operations Workspace Event', 'Rehab Operations Workspace Request'):
    permission_query_conditions[_operations_type] = 'rehab.operations_v13_store.no_query'
    has_permission[_operations_type] = 'rehab.operations_v13_store.no_permission'
scheduler_events['cron']['* * * * *'].append('rehab.operations_v13_metrics.recover_reports')
for _specialty_type in ('Rehab Specialty Record', 'Rehab Specialty Event', 'Rehab Specialty Operation', 'Rehab Specialty Segment'):
    permission_query_conditions[_specialty_type] = 'rehab.specialty_v14_models.no_query'
    has_permission[_specialty_type] = 'rehab.specialty_v14_models.permission'
doc_events['DocShare']['validate'] = ['rehab.permissions.validate_share', 'rehab.specialty_v14_models.deny_sharing']
for absence_source in ('Leave Application', 'Travel Request'):
    doc_events[absence_source] = {
        event: 'rehab.roster_absence.guard_hr_write'
        for event in ('before_submit', 'before_cancel', 'before_update_after_submit')
    }



# Native-permission charge catalogue and versioned order-item charge mappings.
extend_doctype_class.setdefault('Therapy Type', []).append('rehab.charge_native.TherapyChargeMixin')
_charge_after_migrate = [after_migrate] if isinstance(after_migrate, str) else list(after_migrate)
after_migrate = [*_charge_after_migrate, 'rehab.charge_install.install']
_charge_after_install = [after_install] if isinstance(after_install, str) else list(after_install)
after_install = [*_charge_after_install, 'rehab.charge_install.install']
after_migrate = [*after_migrate, 'rehab.equipment_console_install.install']
after_install = [*after_install, 'rehab.equipment_console_install.install']
permission_query_conditions['Rehab Treatment Area'] = 'rehab.equipment_console.area_query'
has_permission['Rehab Treatment Area'] = 'rehab.equipment_console.area_permission'
doc_events.setdefault('Item Price', {}).update({
    'before_validate': 'rehab.charge_native.price_lock',
    'validate': 'rehab.charge_price_api.validate_price',
})
doc_events.setdefault('Item', {})['before_rename'] = 'rehab.charge_native.protect_item_code'
doc_events['Rehab Order']['validate'].append('rehab.charge_binding.validate_order')
extend_doctype_class['Sales Invoice'].append('rehab.charge_native.MultiChargeInvoiceMixin')

# Treatment-owned many-to-many order mappings, managed entirely by Rehab.
extend_doctype_class['Therapy Type'].append('rehab.therapy_catalog.TherapyCatalogMixin')
doc_events['Therapy Type']['validate'] = [doc_events['Therapy Type']['validate'], 'rehab.therapy_catalog.validate']
doc_events['Therapy Type']['on_update'] = 'rehab.therapy_catalog.sync_projection'
doc_events['Therapy Type']['on_trash'] = [doc_events['Therapy Type']['on_trash'], 'rehab.therapy_catalog.archive_projection']
after_migrate = [*after_migrate, 'rehab.therapy_catalog_install.install']
after_install = [*after_install, 'rehab.therapy_catalog_install.install']
after_migrate = [*after_migrate, 'rehab.therapy_properties_install.install']
after_install = [*after_install, 'rehab.therapy_properties_install.install']
after_migrate = [*after_migrate, 'rehab.therapy_resources_install.install']
after_install = [*after_install, 'rehab.therapy_resources_install.install']
after_migrate = [*after_migrate, 'rehab.booking_install.install']
after_install = [*after_install, 'rehab.booking_install.install']
doc_events['Therapy Type']['validate'].append('rehab.booking_settings.validate')
after_migrate = [*after_migrate, 'rehab.therapy_definition.install']
after_install = [*after_install, 'rehab.therapy_definition.install']
after_migrate = [*after_migrate, 'rehab.staff_project_install.install']
after_install = [*after_install, 'rehab.staff_project_install.install']
doc_events['DocShare']['validate'].append('rehab.booking_store.no_share')
for _booking_record in ('Rehab Booking Series', 'Rehab Group Session', 'Rehab Group Arrival', 'Rehab Booking Operation', 'Rehab Booking Wait'):
    permission_query_conditions[_booking_record] = 'rehab.booking_store.no_query'
    has_permission[_booking_record] = 'rehab.booking_store.no_permission'

after_migrate = [*after_migrate, 'rehab.team_console_install.install']
after_install = [*after_install, 'rehab.team_console_install.install']

permission_query_conditions.update({'Rehab Staff Roster Plan': 'rehab.roster_permissions.plan_query', 'Rehab Staff Roster Slot': 'rehab.roster_permissions.slot_query'})
has_permission.update({name: 'rehab.roster_permissions.permission' for name in ('Rehab Staff Roster Plan', 'Rehab Staff Roster Slot')})
after_migrate = [*after_migrate, 'rehab.roster_console_install.install']
after_install = [*after_install, 'rehab.roster_console_install.install']

after_migrate = [*after_migrate, 'rehab.roster_detail_install.install']
after_install = [*after_install, 'rehab.roster_detail_install.install']

permission_query_conditions['Rehab Team Dispatch Item'] = 'rehab.dispatch_permissions.query'
has_permission['Rehab Team Dispatch Item'] = 'rehab.dispatch_permissions.permission'
after_migrate = [*after_migrate, 'rehab.dispatch_install.install']
after_install = [*after_install, 'rehab.dispatch_install.install']

extend_doctype_class.setdefault('Patient', []).append('rehab.patient_registration_guard.RegistrationPatientMixin')
doc_events['Patient'].setdefault('before_validate', []).append('rehab.patient_registration_guard.validate')
after_migrate = [*after_migrate, 'rehab.patient_registration_install.install']
after_install = [*after_install, 'rehab.patient_registration_install.install']

extend_doctype_class.setdefault('Patient Encounter', []).append('rehab.patient_visit_guard.VisitEncounterMixin')
doc_events.setdefault('Patient Encounter', {}).setdefault('before_validate', []).append('rehab.patient_visit_guard.protect')
doc_events['Patient Encounter'].setdefault('before_cancel', []).append('rehab.patient_visit_guard.protect_cancel')
for _visit_bound_type in ('Rehab Order', 'Rehab Assessment Task'):
    doc_events.setdefault(_visit_bound_type, {}).setdefault('before_validate', []).append('rehab.patient_visit_guard.lock_binding')
after_migrate = [*after_migrate, 'rehab.patient_visit_install.install']
after_install = [*after_install, 'rehab.patient_visit_install.install']

after_migrate = [*after_migrate, 'rehab.doctor_workstation_install.install']

after_install = [*after_install, 'rehab.doctor_workstation_install.install']

# Approved defaults are initialized once; subsequent site changes take priority.
after_install = [*after_install, 'rehab.system_admin_bootstrap.install']
after_migrate = [*after_migrate, 'rehab.system_admin_bootstrap.install']
after_install = [*after_install, 'rehab.scale_bank_install.install_permissions']
after_migrate = [*after_migrate, 'rehab.scale_bank_install.install_permissions']
after_install = [*after_install, 'rehab.console_menu.install']
after_migrate = [*after_migrate, 'rehab.console_menu.install']
after_install = [*after_install, 'rehab.order_classification_install.install']
after_migrate = [*after_migrate, 'rehab.order_classification_install.install']
after_install = [*after_install, 'rehab.department_mapping_install.install']
after_migrate = [*after_migrate, 'rehab.department_mapping_install.install']
after_install = [*after_install, 'rehab.medical_department_install.install']
after_migrate = [*after_migrate, 'rehab.medical_department_install.install']
after_install = [*after_install, 'rehab.medical_staff_install.install']
after_migrate = [*after_migrate, 'rehab.medical_staff_install.install']
after_install = [*after_install, 'rehab.employee_directory.install']
after_migrate = [*after_migrate, 'rehab.employee_directory.install']
rehab_employee_directory_impact = ['rehab.employee_directory.impact']
extend_doctype_class.setdefault('Healthcare Practitioner', []).append('rehab.medical_staff.StaffPractitionerMixin')
doc_events.setdefault('Healthcare Practitioner', {}).setdefault('before_validate', []).append('rehab.medical_staff.native_guard')
doc_events['Healthcare Practitioner']['before_rename'] = 'rehab.medical_staff.protect_name'
doc_events.setdefault('Patient Encounter', {}).setdefault('before_validate', []).append('rehab.medical_staff.guard_encounter')
doc_events.setdefault('Medical Department', {}).update({
    'validate': 'rehab.medical_departments.validate',
    'on_trash': 'rehab.medical_departments.protect_identity',
    'before_rename': 'rehab.medical_departments.protect_identity',
})
for _medical_selection_type in ('Therapy Type', 'Rehab Therapy Team', 'Rehab Staff Roster Plan', 'Rehab Order', 'Patient Encounter'):
    _medical_validate = doc_events.setdefault(_medical_selection_type, {}).get('validate', [])
    doc_events[_medical_selection_type]['validate'] = (
        [_medical_validate] if isinstance(_medical_validate, str) else list(_medical_validate)
    ) + ['rehab.medical_departments.guard_selection']
permission_query_conditions['Rehab Department Mapping'] = 'rehab.department_mapping.query_condition'
has_permission['Rehab Department Mapping'] = 'rehab.department_mapping.permission'
_department_validate = doc_events.setdefault('Department', {}).get('validate', [])
doc_events['Department']['validate'] = (
    [_department_validate] if isinstance(_department_validate, str) else list(_department_validate)
) + ['rehab.department_mapping.guard_department']
for _department_scoped_type in ('Rehab Therapy Team', 'Rehab Staff Roster Plan', 'Rehab Order'):
    _prior_validate = doc_events.setdefault(_department_scoped_type, {}).get('validate', [])
    doc_events[_department_scoped_type]['validate'] = (
        [_prior_validate] if isinstance(_prior_validate, str) else list(_prior_validate)
    ) + ['rehab.department_mapping.guard_selection']

after_install = [*after_install, 'rehab.job_permissions.install']
after_migrate = [*after_migrate, 'rehab.job_permissions.install']
permission_query_conditions["Patient Encounter"] = "rehab.physician_intake.encounter_query"
has_permission["Patient Encounter"] = "rehab.physician_intake.encounter_permission"
after_install = [*after_install, 'rehab.six_job_migration.migrate']
after_migrate = [*after_migrate, 'rehab.six_job_migration.migrate']
for _finance_type, _query in (("Sales Invoice", "invoice_query"), ("Payment Entry", "payment_query"),
                              ("Account", "account_query"), ("Customer", "customer_query")):
    permission_query_conditions[_finance_type] = "rehab.execution_charge_scope." + _query
    has_permission[_finance_type] = "rehab.execution_charge_scope.native_permission"

after_install = [*after_install, "rehab.execution_charge_install.install"]
after_migrate = [*after_migrate, "rehab.execution_charge_install.install"]

# Deny handlers compose with the existing dedicated display restrictions.
permission_query_conditions["Inpatient Record"] = [
    permission_query_conditions["Inpatient Record"], "rehab.clinical_job_scope.admission_query",
]
has_permission["Inpatient Record"] = [
    has_permission["Inpatient Record"], "rehab.clinical_job_scope.admission_permission",
]
permission_query_conditions["Therapy Plan"] = "rehab.clinical_job_scope.plan_query"
has_permission["Therapy Plan"] = "rehab.clinical_job_scope.plan_permission"

# Department metadata and change history stay within the rehabilitation app.
after_install = [*after_install, "rehab.department_profiles.install"]
after_migrate = [*after_migrate, "rehab.department_profiles.install"]
doc_events["Department"]["validate"].append("rehab.department_profiles.guard")
doc_events["Department"].update({
    "after_insert": "rehab.department_profiles.on_insert",
    "on_update": "rehab.department_profiles.on_update",
    "after_rename": "rehab.department_profiles.renamed",
    "after_delete": "rehab.department_profiles.removed",
})
doc_events.setdefault("Rehab Department Mapping", {})["on_update"] = "rehab.department_profiles.mapping_change"


# Native HR and private-file checks remain independent of the console UI.
before_request.insert(0, "rehab.console.permission_cache.ensure_current")
persistent_cache_keys = ["rehab_permission_revision"]
after_request += [
    "rehab.console.navigation.filter_navigation_response",
    "rehab.console.suite_file_access.ensure_utf8_private_file_response",
]
boot_session = ["rehab.console.navigation.filter_boot"]
extend_doctype_class.setdefault("Employee", []).append("rehab.console.console_employees.EmployeeDirectoryMixin")
extend_doctype_class["File"].append("rehab.console.suite_file_access.PrivateFileDownload")


def _chain_event(doctype, event, handler):
    events = doc_events.setdefault(doctype, {})
    existing = events.get(event, [])
    events[event] = ([existing] if isinstance(existing, str) else list(existing)) + [handler]


for _event in ("on_update", "after_delete", "after_rename"):
    _chain_event("Department", _event, "rehab.console.console_departments.tree_changed")
for _doctype in ("Custom DocPerm", "Role", "User Permission", "User"):
    _chain_event(_doctype, "on_update", "rehab.console.permission_cache.schedule_refresh")
    if _doctype != "User":
        _chain_event(_doctype, "after_delete", "rehab.console.permission_cache.schedule_refresh")

# Apply extra limits only to the supported Rehab business RPCs. The hooks can only deny.
from rehab.role_scope import TARGETS as _role_targets

for _scoped in _role_targets:
    for _hook_map, _hook_name in ((permission_query_conditions, "query"), (has_permission, "permission")):
        _prior = _hook_map.get(_scoped, [])
        _hook_map[_scoped] = ([_prior] if isinstance(_prior, str) else list(_prior)) + ["rehab.role_scope." + _hook_name]
    for _action in ("validate", "before_cancel", "on_trash", "before_update_after_submit"):
        _chain_event(_scoped, _action, "rehab.role_scope.guard")
for _audited in ("User", "Rehab Individual Authorization", "Custom DocPerm"):
    _chain_event(_audited, "on_update", "rehab.role_audit.changed")
_chain_event("Custom DocPerm", "after_delete", "rehab.role_audit.changed")

after_install = [*after_install, "rehab.organization_profiles.install"]
after_migrate = [*after_migrate, "rehab.organization_profiles.install"]
_chain_event("Company", "after_insert", "rehab.organization_profiles.inserted")
_chain_event("Company", "after_rename", "rehab.organization_profiles.renamed")
_chain_event("Company", "after_delete", "rehab.organization_profiles.removed")
for _organization_doc in ("Rehab Order", "Rehab Staff Roster Plan", "Rehab Therapy Team", "Rehab Treatment Task", "Rehab Patient Episode", "Rehab Assessment Task"):
    _chain_event(_organization_doc, "before_insert", "rehab.organization_profiles.guard")

after_install = [*after_install, "rehab.roster_renewal.install"]
after_migrate = [*after_migrate, "rehab.roster_renewal.install"]
scheduler_events["cron"].setdefault("10 2 * * *", []).append("rehab.roster_renewal.tick")

after_install = [*after_install, "rehab.room_policy.install"]
after_migrate = [*after_migrate, "rehab.room_policy.install"]

permission_query_conditions["Rehab Outpatient Followup"] = "rehab.outpatient_followup.no_query"
has_permission["Rehab Outpatient Followup"] = "rehab.outpatient_followup.no_permission"
doc_events["DocShare"]["validate"].append("rehab.outpatient_followup.no_share")
