"""Install V14 metadata. Grant assignment and business configuration are separate."""
import frappe

from rehab.specialty_v14_models import PRIVATE_TYPES, OPERATION, RECORD, SEGMENT

RESEARCH_ROLES = ('Rehab Researcher', 'Rehab Research Reviewer', 'Rehab Research Technician',
                  'Rehab Research Custodian')
SPECIALTY_ROLES = ('Rehab Speech Therapist', 'Rehab Nutritionist')


def install():
    if not all(frappe.db.table_exists(doctype) for doctype in PRIVATE_TYPES):
        return
    frappe.db.add_unique(OPERATION, ['actor', 'request_id'], 'specialty_actor_request')
    frappe.db.add_unique(SEGMENT, ['record', 'external_key'], 'specialty_original_segment')
    frappe.db.add_unique(SEGMENT, ['record', 'sequence'], 'specialty_segment_sequence')
    frappe.db.add_index(RECORD, ['kind', 'project_key', 'subject_key', 'status'], 'specialty_research_scope')
    frappe.db.add_index(RECORD, ['kind', 'source_name', 'menu_code'], 'specialty_native_source')
