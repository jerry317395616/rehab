"""Read-only native consent projection; no source confirmation is transplanted."""
import json
from pathlib import Path
from unittest.mock import patch
import frappe,rehab

O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();checks=[]
def check(label,value):
    assert value,label
    checks.append(label);print('PASS '+label,flush=True)
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import document_v10_store as S,document_v10_signing as G,document_v10_documents as D,document_v10_sources as Src,consent_api as C
    frappe.set_user('Administrator')
    fixture=json.loads((O/'v10-output-request-fixture.json').read_text());doc=S.read(fixture['consent_index']);ref=Src.effective_source(doc)
    source=Src.read_source(ref['doctype'],ref['name']);digest=source['digest'];sections=source['sections'];chain=G.progress(doc)['chain']
    case,snapshot,fresh,party=C.staff_case(ref['name']);native=C.result(case,snapshot,fresh,party)
    detail=D.detail(doc.name);projection=detail['consent']
    check('native consent fields come from the original authorized case and snapshot',projection['scope']=='Source' and projection['source_name']==case.name and projection['template']==case.template and projection['template_version']==snapshot['version'] and projection['activity_source']['name']==case.source_name)
    check('projection never substitutes issuance for actual disclosure or invents acknowledgement',projection['issued_at']==str(case.issued_at) and projection['occurred_at'] is None and projection['read_confirmed'] is None)
    check('native capture metadata matches real original evidence and stays source-scoped',{row['name'] for row in projection['captures']}=={row['name'] for row in native['captures']} and all(row['scope']=='Source' and row['evidence_type']=='非CA确认' and 'capture' not in row for row in projection['captures']))
    check('projection does not change source digest or current document signature chain',Src.read_source(ref['doctype'],ref['name'])['digest']==digest and Src.read_source(ref['doctype'],ref['name'])['sections']==sections and detail['chain']==chain and S.read(doc.name).content_digest==doc.content_digest)
    original_template=C.template
    def withdrawn(name,*args,**kwargs):
        template=original_template(name,*args,**kwargs);template.status='Withdrawn';return template
    with patch.object(C,'template',side_effect=withdrawn):
        projection=D.detail_projection(source)['consent']
        check('template withdrawal fault injection is shown as unavailable without fake unsigned state',projection['status']=='Unavailable' and projection['template_status']=='Withdrawn' and (projection['patient_status']!='Pending'))
    try:
        with patch.object(C,'staff_case',side_effect=frappe.PermissionError):D.detail_projection(source)
    except frappe.PermissionError:check('revoked native source access refuses the projection',True)
    else:raise AssertionError('Expected native source revocation denial')
    (O/'v10-consent-projection-results.json').write_text(json.dumps(dict(checks=checks,failures=[])))
    print('RESULT '+str(len(checks))+' passed 0 failed',flush=True)
finally:frappe.db.rollback();frappe.destroy()
