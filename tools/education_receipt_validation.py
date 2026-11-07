"""Validate real persisted teaching sends and patient-session receipts, read only."""
import argparse,json
from pathlib import Path
import frappe
from frappe.utils import get_datetime
parser=argparse.ArgumentParser();parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
args=parser.parse_args();frappe.init(args.site);frappe.connect()
try:
    from rehab import education_api as E
    from rehab.education_rules import ASSIGNMENT,CONSENT,EVENT,canonical,digest,POLICY
    frappe.set_user('Administrator')
    manifest=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+args.site+'.json').read_text())['objects']
    grant=frappe.get_doc('Rehab Patient Access',manifest['education-portal-access']['name'])
    assert grant.status=='Active' and grant.consented_at and grant.portal_user.endswith('@example.invalid')
    assert frappe.db.get_value('Patient',grant.patient,'patient_name').startswith('【演示】') and grant.company=='【演示】康复业务中心'
    enrollments=frappe.get_all(CONSENT,filters={'access':grant.name},fields=['name','owner','portal_user','policy_json','policy_digest','status','confirmed_at'])
    assert len(enrollments)>=2 and sum(row.status=='Active' for row in enrollments)==1
    for row in enrollments:
        assert row.owner==grant.portal_user==row.portal_user and row.policy_json==canonical(POLICY) and row.policy_digest==digest(POLICY)
        events=frappe.get_all(EVENT,filters={'consent':row.name},fields=['actor','action'])
        assert events and all(event.actor==grant.portal_user for event in events)
    total=0
    for index in range(60):
        doc=frappe.get_doc(ASSIGNMENT,manifest[f'education-sent-{index}']['name'])
        assert (doc.patient,doc.company,doc.portal_user,doc.access)==(grant.patient,grant.company,grant.portal_user,grant.name)
        assert doc.status=='Available' and doc.sent_by=='rehab_demo_nurse_20261025@example.invalid' and doc.opened_at and doc.acknowledged_at
        assert get_datetime(doc.sent_at)<=get_datetime(doc.opened_at)<=get_datetime(doc.acknowledged_at)
        assert canonical(json.loads(doc.content_json))==doc.content_json and digest(json.loads(doc.content_json))==doc.content_digest
        confirmation=frappe.get_doc(CONSENT,doc.consent)
        assert confirmation.policy_digest==doc.consent_digest and get_datetime(confirmation.confirmed_at)<=get_datetime(doc.sent_at)
        events=frappe.get_all(EVENT,filters={'assignment':doc.name},fields=['action','actor'])
        assert sum(event.action=='opened' for event in events)==1 and sum(event.action=='acknowledged' for event in events)==1
        assert all(event.actor==grant.portal_user for event in events if event.action in ('opened','acknowledged'))
        original=frappe.get_doc(ASSIGNMENT,manifest[f'education-assignment-{index}']['name'])
        assert original.status=='Draft' and not original.sent_at
        original_grant=frappe.get_doc('Rehab Patient Access',manifest[f'patient-{index}-portal-access']['name'])
        assert original_grant.status=='Pending Consent' and not original_grant.consented_at
        total+=1
    result=E.get_queue(company=grant.company,search='宣教闭环专用患者',status='Acknowledged')
    assert result['total']>=60 and len(result['rows'])==20
    print(json.dumps(dict(passed=True,persisted_nurse_sends=total,actual_patient_open_receipts=total,actual_patient_received_receipts=total,
        receipts_not_rewritten=True,patient_owned_enrollment_and_renewal=True,original_sixty_pending_grants_preserved=True,staff_receipt_query_verified=True)))
finally:frappe.db.rollback();frappe.destroy()
