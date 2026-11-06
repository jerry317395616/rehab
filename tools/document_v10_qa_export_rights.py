"""Real outputs plus process-only export-permission fault injection; no role edits."""
import io,json,zipfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import frappe,rehab
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();checks=[]
def check(label,value=True):
    assert value,label
    checks.append(label);print('PASS '+label,flush=True)
def denied(fn):
    mark='export_scope_'+uuid4().hex[:10];frappe.db.savepoint(mark)
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError):
        frappe.db.rollback(save_point=mark);frappe.clear_messages();return True
    raise AssertionError('Expected export denial')
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import document_v10_store as S,document_v10_metrics as M,document_v10_quality as Q
    frappe.set_user('Administrator');made=json.loads((O/'v10-quality-results.json').read_text())['created']
    ref=dict(doctype='Rehab Assessment Task',name=made['task'])
    check('real authorized raw clinical material succeeds',M.material(ref)['name']==made['task'])
    M.download_report(made['report']);check('real authorized CSV returns file bytes',frappe.local.response.filecontent.startswith(b'\xef\xbb\xbf'))
    M.download_package(made['package']);check('real authorized ZIP contains material manifest','manifest.json' in zipfile.ZipFile(io.BytesIO(frappe.local.response.filecontent)).namelist())
    original=frappe.permissions.has_permission
    def export_removed(doctype,ptype='read',*args,**kwargs):
        if doctype=='Rehab Assessment Task' and ptype=='export':return False
        return original(doctype,ptype,*args,**kwargs)
    # Inject only one native export permission failure, leaving every read gate
    # real. The patch lives in this process and never changes stored privileges.
    with patch('frappe.has_permission',side_effect=export_removed),patch('frappe.permissions.has_permission',side_effect=export_removed):
        check('source remains actually readable under export-only fault',Q.source(ref)['name']==made['task'])
        check('raw clinical material denies export-only revocation',denied(lambda:M.material(ref)))
        check('report material denies underlying source export revocation',denied(lambda:M.material(dict(doctype=S.RECORD,name=made['report']))))
        check('issue material denies underlying source export revocation',denied(lambda:M.material(dict(doctype=S.RECORD,name=made['issue']))))
        check('existing actual CSV denies source export-only revocation',denied(lambda:M.download_report(made['report'])))
        check('existing actual ZIP denies source export-only revocation',denied(lambda:M.download_package(made['package'])))
    M.download_report(made['report']);check('CSV works after injected fault is removed',bool(frappe.local.response.filecontent))
    M.download_package(made['package']);check('ZIP works after injected fault is removed',bool(frappe.local.response.filecontent))
    frappe.db.commit();(O/'v10-export-rights-results.json').write_text(json.dumps(dict(checks=checks,failures=[],injection='process-local native Assessment Task export denial only; read remains real; no stored permission edits')))
    print('RESULT '+str(len(checks))+' passed 0 failed',flush=True)
finally:frappe.db.rollback();frappe.destroy()
