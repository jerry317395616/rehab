"""Actual private PDF generation, never a fabricated signature, QA site only."""
import json,os
from pathlib import Path
from uuid import uuid4
import frappe,rehab
O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
assert Path(rehab.__file__).resolve().is_relative_to(O/'v6-candidate')
frappe.init('test_rehab_outday_20261101');frappe.connect()
try:
    assert frappe.conf.db_name=='test_rehab_outday_20261101' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import clinical_v8_api as a,clinical_v8_store as s
    f=json.loads((O/'v8-clinical-fixture.json').read_text());frappe.set_user(f['users']['doctor']['user']);frappe.local.session.data.csrf_token='qa-internal-only'
    data=dict(name=f['v8_browser_task'],mode='print',mask='code_only',purpose='【演示】隔离环境实际PDF核验',format='pdf')
    p=a.preview('02','output',data);r=a.command('report_output',str(uuid4()),frappe.as_json(dict(data,token=p['token'])))
    doc=s.read(r['name']);value=json.loads(doc.content_json);file=frappe.get_doc('File',value['file']);payload=file.get_content()
    assert payload.startswith(b'%PDF-') and len(payload)>1000 and file.is_private
    try:s.evidence(dict(doctype='Rehab Order',name=f['v8_order']),f['patient'],f['encounter'],True)
    except frappe.ValidationError:frappe.clear_messages()
    else:raise AssertionError('Unsigned order cannot be completed clinical evidence')
    f.update(v8_pdf_output=r['name'],v8_pdf_url=r['download_url'],v8_pdf_file_url=file.file_url)
    os.umask(0o077);(O/'v8-clinical-fixture.json').write_text(json.dumps(f,ensure_ascii=False));(O/'v8-clinical-fixture.json').chmod(0o600)
    frappe.db.commit();print('V8_ACTUAL_PRIVATE_PDF_GENERATED_NO_SIGNATURE_FABRICATED',flush=True)
finally:frappe.db.rollback();frappe.destroy()
