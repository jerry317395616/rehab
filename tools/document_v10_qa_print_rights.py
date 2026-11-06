"""Read-only capability check; export revocation is injected only in-process."""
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
    from rehab import document_v10_store as S,document_v10_signing as G,document_v10_documents as D
    frappe.set_user('Administrator')
    names=frappe.get_all(S.RECORD,filters={'kind':'Communication','author':'Administrator','status':'Pending Signature'},pluck='name',limit_page_length=20)
    doc=next(S.read(name) for name in names if D.detail(name)['fresh'])
    cap=G.progress(doc)['permissions'];check('real authorized document exposes print and export separately',cap['print'] is True and cap['export'] is True)
    native=frappe.has_permission
    with patch('frappe.has_permission',side_effect=lambda *args,**kwargs:False if (args[1] if len(args)>1 else kwargs.get('ptype','read'))=='export' else native(*args,**kwargs)):
        cap=D.detail(doc.name)['permissions']
        check('permission fault injection revokes export while preserving print and read',cap['print'] is True and cap['export'] is False and S.read(doc.name).name==doc.name)
    made=json.loads((O/'v10-quality-results.json').read_text())['created'];cap=D.detail('Rehab Assessment Task|'+made['task'])['permissions']
    check('unfrozen clinical source has no document print or export capability',cap['print'] is False and cap['export'] is False)
    (O/'v10-print-rights-results.json').write_text(json.dumps(dict(checks=checks,failures=[])))
    print('RESULT '+str(len(checks))+' passed 0 failed',flush=True)
finally:frappe.db.rollback();frappe.destroy()
