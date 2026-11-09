"""Freeze prior clinical/nursing data and current admission facts before assessment cases."""
import argparse,json
from pathlib import Path
import frappe
from demo_nursing_sheet_history_guard import snapshot as previous_snapshot
from demo_nursing_history_guard import sha


def snapshot():
    from demo_nursing_workspace_seed import Seed
    s=Seed();prior=previous_snapshot();documents={};files={};parents=[]
    for i in range(60):
        parents.append(s.name('treatment-verify-'+str(i)))
        for dt,key in (('Patient','patient-'),('Inpatient Record','admission-')):
            name=s.original(key+str(i));documents[dt+'|'+name]=sha(json.dumps(frappe.get_doc(dt,name).as_dict(),ensure_ascii=False,sort_keys=True,default=str).encode())
    for name in frappe.get_all('Rehab Treatment Workspace',filters={'kind':'Output','source_name':['in',parents]},pluck='name',limit_page_length=1001):
        doc=frappe.get_doc('Rehab Treatment Workspace',name);content=json.loads(doc.content_json)
        if not content.get('basis',{}).get('sheet'):continue
        documents[doc.doctype+'|'+name]=sha(json.dumps(doc.as_dict(),ensure_ascii=False,sort_keys=True,default=str).encode())
        file=frappe.get_doc('File',content['file']);p=Path(file.get_full_path()).resolve();assert file.is_private and p.is_relative_to(Path(frappe.get_site_path('private/files')).resolve());files[name]=sha(p.read_bytes())
    assert len(files)>=60
    return dict(previous=prior,admissions_and_previous_sheets=documents,private_sheet_bytes=files)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('phase',choices=['before','after']);args=p.parse_args();frappe.init('rehab.myyr.top');assert frappe.conf.db_name=='rehab_20261022';frappe.connect()
    try:
        frappe.set_user('Administrator');value=snapshot();path=Path(frappe.get_site_path('private/files/rehab-demo-assessment-history-before.json'));assert not path.is_symlink()
        if args.phase=='before':assert not path.exists();path.write_text(json.dumps(value,ensure_ascii=False));path.chmod(0o600)
        else:assert json.loads(path.read_text())==value,'Prior documents, admission facts, files, configuration or proof registry changed'
        print(json.dumps(dict(passed=True,phase=args.phase,previous_clinical_documents=len(value['previous']['original']['originals']),previous_nursing_documents=len(value['previous']['nursing_documents']),admissions_and_sheets=len(value['admissions_and_previous_sheets']),private_sheets=len(value['private_sheet_bytes']),retained=args.phase=='after')))
    finally:frappe.db.rollback();frappe.destroy()
