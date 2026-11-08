"""Freeze existing nursing documents and immutable files before ward-sheet data."""
import argparse,json
from pathlib import Path
import frappe
from demo_nursing_history_guard import sha,snapshot as original_snapshot


def snapshot():
    from rehab import treatment_v9_store as S
    folder=Path(frappe.get_site_path('private/files'))
    state=json.loads((folder/'rehab-demo-nursing/REHAB_DEMO_NURSING_20261109_V1-state.json').read_text())
    assert state['site']==frappe.local.site
    names=list(set(state['objects'].values()));documents={};files={}
    for dt in ('Rehab Order','Therapy Plan','Rehab Treatment Task','Rehab Nursing Task','Rehab Clinical Record',
        'Rehab Treatment Workspace','Rehab Clinical Template','Rehab Assessment Task','Patient Assessment Template','Rehab Staff Shift'):
        for name in frappe.get_all(dt,filters={'name':['in',names]},pluck='name',limit_page_length=2001):
            doc=frappe.get_doc(dt,name)
            documents[dt+'|'+name]=sha(json.dumps(doc.as_dict(),sort_keys=True,ensure_ascii=False,default=str).encode())
            if dt==S.RECORD and doc.kind=='Output':
                value=json.loads(doc.content_json);file=frappe.get_doc('File',value['file'])
                assert file.is_private and file.attached_to_doctype==dt and file.attached_to_name==name
                path=Path(file.get_full_path()).resolve();assert path.is_relative_to(folder.resolve())
                files[name]=sha(path.read_bytes())
    assert len(documents)>=1500 and len(files)==60,(len(documents),len(files))
    return dict(original=original_snapshot(),nursing_documents=documents,original_private_output_bytes=files)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('phase',choices=['before','after']);args=p.parse_args()
    frappe.init('rehab.myyr.top');assert frappe.conf.db_name=='rehab_20261022';frappe.connect()
    try:
        frappe.set_user('Administrator');value=snapshot();path=Path(frappe.get_site_path('private/files/rehab-demo-nursing-sheet-history-before.json'));assert not path.is_symlink()
        if args.phase=='before':
            assert not path.exists();path.write_text(json.dumps(value,ensure_ascii=False));path.chmod(0o600)
        else:assert json.loads(path.read_text())==value,'Original clinical or nursing documents, files, configuration or proof registry changed'
        print(json.dumps(dict(passed=True,stage=args.phase,original_clinical_documents=len(value['original']['originals']),nursing_documents=len(value['nursing_documents']),original_private_outputs=len(value['original_private_output_bytes']),retained=args.phase=='after')))
    finally:frappe.db.rollback();frappe.destroy()
