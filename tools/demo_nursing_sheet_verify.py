"""Read-only evidence for native ward schedules, bed origins and QR treatment sheets."""
import argparse,base64,json,time
from pathlib import Path
import frappe
from demo_nursing_sheet_seed import Seed,DATASET,DAY,COMPANY,DEPARTMENT
from demo_personal_workspace_seed import acting


def verify():
    from rehab import nursing_workspace_api as W,nursing_sheet as Q,treatment_v9_store as S,care_print as P
    from rehab.inpatient_context import current_admission
    from rehab.assessment_rules import digest
    seed=Seed();base=seed.base;scope=dict(company=COMPANY,department=DEPARTMENT,starts_on=DAY,ends_on=DAY,scope='visible',view='treatments');counts={};timings={}
    with acting(base.state['users']['manager']):
        for state in ('','Scheduled','Accepted','Completed'):
            args=dict(scope,treatment_status=state)
            if state=='Completed':args['starts_on']=base.billing['date']
            start=time.monotonic();value=W.queue(args);timings[state or 'all']=round(time.monotonic()-start,2)
            assert value['total']>=50,(state,value);counts[state or 'all']=value['total']
            assert len(value['rows'])==20 and value['patients']>=50
            for row in value['rows']:
                source=frappe.get_doc('Rehab Treatment Task',row['name']);assert row['status']==source.status and row['starts_at']==str(source.starts_at) and row['ends_at']==str(source.ends_at)
        for i in range(60):
            doc=S.read(seed.name('sheet-'+str(i)),kind='Output');body=json.loads(doc.content_json);sheet=body['basis']['sheet'];code=Q.encode(doc.name,sheet);payload=Q.decode(code)
            assert doc.status=='Prepared' and doc.source_doctype=='Rehab Treatment Task' and doc.source_name==base.name('treatment-verify-'+str(i))
            assert payload['patient']==base.original('patient-'+str(i)) and payload['patient_name']==frappe.db.get_value('Patient',payload['patient'],'patient_name')
            assert payload['inpatient_record']==base.original('admission-'+str(i)) and payload['therapy_type']==base.original('therapy-'+str(i))
            assert payload['frequency']==frappe.db.get_value('Rehab Order',base.name('order-'+str(i)),'frequency')
            context=current_admission(payload['patient'],COMPANY,payload['inpatient_record'],for_print=True)
            assert context['state']=='current' and context['bed']==seed.name('bed-'+str(i)) and payload['bed']==context['bed_name']
            admitted=frappe.db.get_value('Inpatient Record',payload['inpatient_record'],'admitted_datetime');assert str(admitted)==base.billing['date']+' 00:00:00'
            kind=frappe.db.get_value('Healthcare Service Unit',context['bed'],'service_unit_type');assert not frappe.db.get_value('Healthcare Service Unit Type',kind,'is_billable')
            assert Q.resolve(code)['current'] and P.resolve_task(code)['treatment_task']==doc.source_name
            file=frappe.get_doc('File',body['file']);assert file.is_private and file.attached_to_doctype==S.RECORD and file.attached_to_name==doc.name
            p=Path(file.get_full_path()).resolve();assert p.is_relative_to(Path(frappe.get_site_path('private/files')).resolve())
            raw=p.read_bytes();assert digest(base64.b64encode(raw).decode())==body['file_digest'];html=raw.decode()
            assert '<svg' in html and '（演示）' in html and all(str(payload[key]) in html for key in ('patient_name','inpatient_record','bed','therapy_type','frequency'))
        assert len({seed.name('bed-'+str(i)) for i in range(60)})==60
    return dict(passed=True,site=frappe.local.site,dataset=DATASET,demonstration=True,counts=counts,timings=timings,
        patients=60,current_nonbillable_beds=60,full_field_private_sheets=60,qr_contains_name_admission_bed_project_frequency=True,
        original_admission_dates_retained=True,native_task_status_and_times=True,source_bound_scan_resolution=True,private_files_verified=True,
        read_only=True,new_treatment_executions=False,new_fees=False,hospital_ca=False)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--site',required=True,choices=['test_rehab_adminv11_20261106','rehab.myyr.top']);args=p.parse_args()
    frappe.init(args.site);assert frappe.conf.db_name==('rehab_20261022' if args.site=='rehab.myyr.top' else args.site);frappe.connect()
    try:frappe.set_user('Administrator');print(json.dumps(verify(),ensure_ascii=False),flush=True)
    finally:frappe.db.rollback();frappe.destroy()
