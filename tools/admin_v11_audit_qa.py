"""Exercise real audit isolation and output, only in this task's private QA site."""
import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import frappe,rehab
from frappe.utils import now_datetime,add_to_date

O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
SITE='test_rehab_adminv11_20261106'
passed=[]
def yes(label):passed.append(label);print('PASS '+label,flush=True)
def reject(fn,label):
    try:fn()
    except (frappe.ValidationError,frappe.PermissionError,frappe.AuthenticationError):yes(label);return
    raise AssertionError(label)

def main():
    assert Path(rehab.__file__).resolve().is_relative_to(O/'admin-v11-candidate')
    frappe.init(SITE);frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.conf.db_name==SITE and frappe.conf.pause_scheduler and frappe.conf.mute_emails
        from rehab import admin_v11_audit as X,admin_v11_api as W,admin_api as A
        from rehab.admin_policy import EVENT,RECORD
        from rehab.admin_install import setup
        setup();f=json.loads((O/'admin-v11-fixture.json').read_text())
        rows=X.listing('admin_events',company=f['company'])['rows'];assert rows;row=rows[0]
        assert 'before_json' not in row and 'data' not in row;yes('audit projection exposes metadata without original payload')
        detail=X.datasets('admin_events',row['name']);assert 'audit_changes' in detail;yes('audit differences come from actual immutable event')
        result=W.workspace('06','12-06-02',native=row['name'],source='admin_events',mode='native',company=f['company'])
        assert result['native']['name']==row['name'];yes('audit workspace retains exact source event')
        request=str(uuid.uuid4());extra=dict(source='admin_events',name=row['name'],expected_version=row['modified'],purpose='【演示】独立QA最小证据验收',request_id=request)
        receipt=X.export_evidence(**extra);frappe.db.commit()
        assert receipt==X.export_evidence(**extra);yes('audit output retries return the same evidence record')
        assert A.receipt(request)['receipt']['name']==receipt['name'];yes('interrupted audit output recovers original receipt')
        reject(lambda:X.export_evidence(**{**extra,'purpose':'【演示】不同的输出用途'}),'same output request cannot change purpose')
        X.download(receipt['name']);content=frappe.local.response.filecontent
        assert content.startswith(b'\xef\xbb\xbf') and b'content_base64' not in content and len(content)<10000;yes('controlled CSV contains bounded metadata and preserves UTF8')
        with patch.object(X,'now_datetime',lambda:add_to_date(now_datetime(),hours=2)):
            reject(lambda:X.download(receipt['name']),'expired evidence cannot be downloaded through old URL')
        user=f['users']['security']['user'];frappe.set_user(user)
        assert X.read('admin_events',row['name'])['name']==row['name'];yes('institution auditor can read minimal cross-module evidence')
        reject(lambda:X.export_evidence(**{**extra,'request_id':str(uuid.uuid4())}),'auditor without separate output role cannot export')
        reject(lambda:X.download(receipt['name']),'another actor cannot reuse evidence download')
        frappe.set_user(f['users']['ordinary']['user'])
        reject(lambda:X.listing('admin_events',company=f['company']),'ordinary clinical account cannot query administrative audit')
        frappe.set_user(f['users']['admin']['user'])
        X.record_denied_response(SimpleNamespace(status_code=403),SimpleNamespace(path='/api/method/rehab.admin_v11_audit.download'))
        assert frappe.db.exists(EVENT,{'actor':frappe.session.user,'action':'Permission Denied'});yes('denied output records only refusal metadata')
        (O/'admin-v11-audit-qa-results.json').write_text(json.dumps(dict(passed=len(passed),failed=0,checks=passed),ensure_ascii=False,indent=2))
        print('ADMIN_V11_AUDIT_RESULT '+str(len(passed))+' passed 0 failed',flush=True)
    finally:frappe.db.rollback();frappe.destroy()

if __name__=='__main__':main()
