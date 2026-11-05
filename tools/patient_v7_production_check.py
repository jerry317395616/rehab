"""Read-only production integration acceptance; roll back audit-side reads."""
import json
from pathlib import Path
import frappe,rehab
assert Path(rehab.__file__).resolve().is_relative_to(Path('/home/zyd/frappe/rehab-bench/apps/rehab'))
frappe.init('rehab.myyr.top');frappe.connect();frappe.set_user('Administrator')
# Standalone verification has no HTTP session object. Keep a transient token in
# this process so bootstrap cannot attempt to persist a nonexistent web session.
frappe.local.session.data.csrf_token='internal-read-only-verification'
try:
    assert frappe.conf.db_name=='rehab_20261022' and not frappe.conf.get('maintenance_mode') and not frappe.conf.get('rehab_pro_frontend_disabled')
    from rehab import patient_v7_api as a
    assert a.bootstrap()['capabilities']['patient_modules']==['01','02','03','04','05']
    result={'patient_modules':5,'list_modes':[],'archive_sections':[],'rules':0,'referrals':0}
    first=None
    for mode in ('current','outpatient','bedside','history'):
        rows=a.patients(mode);result['list_modes'].append(mode)
        if not first:first=next((r for r in rows['rows'] if r.get('encounter_key')),None)
    assert first
    for tab in ('overview','risks','reports','orders','documents','aftercare','timeline','notes'):
        a.archive(first['patient'],first['encounter_key'],tab=tab);result['archive_sections'].append(tab)
    a.episodes(first['patient'],first['encounter_key']);a.hold_list(first['patient'],first['encounter_key'])
    for company in a.options()['companies']:
        for kind in ('inpatient','outpatient'):a.screening_queue(company['name'],kind=kind)
    a.referrals();a.export_jobs();a.my_notices()
    assert not frappe.db.exists('User',{'name':['like','qa_v6_admin_20261105_%']})
    print('V7_PATIENT_PRODUCTION_READ_ONLY_ACCEPTANCE_OK '+json.dumps(result))
finally:frappe.db.rollback();frappe.destroy()
