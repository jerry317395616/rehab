import json
from pathlib import Path
import frappe
frappe.init('test_rehab_adminv11_20261106');frappe.connect();frappe.set_user('Administrator')
try:
    from rehab.assessment_api import _visible_link
    from rehab.protocol_permissions import fields_allowed
    from rehab.referral_api import visit
    manifest=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-test_rehab_adminv11_20261106.json').read_text())['objects']
    for index in (0,1,2):
        row=manifest[f'patient-{index}'];encounter=row['encounter'];kind='Inpatient Record' if encounter.startswith('ip:') else 'Patient Encounter'
        for account in ('rehab_demo_reviewer_20261025@example.invalid',f'rehab_demo_t{index%3+1}_20261025@example.invalid'):
            checks=dict(index=index,user=account,patient=_visible_link('Patient',row['name'],account),
                visit=_visible_link(kind,encounter[3:],account),fields=fields_allowed(kind,{'patient','company','medical_department'},account))
            try:visit(row['name'],encounter,account);checks['ok']=True
            except Exception as error:checks['error']=str(error)
            print(json.dumps(checks,ensure_ascii=False))
finally:frappe.db.rollback();frappe.destroy()
