"""Exercise real audit isolation and output, only in this task's private QA site."""
import json
import csv
import io
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import frappe,rehab
from frappe.utils import now_datetime,add_to_date

O=Path('/home/zyd/frappe/operations/rehab-discharge-20261102')
SITE='test_rehab_adminv11_20261106'
passed=[]
role_backups={}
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
        from rehab.admin_policy import EVENT,RECORD,controlled,canonical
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
        frappe.set_user('Administrator')
        for key in ('doctor','security'):
            account=frappe.get_doc('User',f['users'][key]['user']);role_backups[account.name]=[r.role for r in account.roles]
            if 'Rehab Audit Exporter' not in role_backups[account.name]:account.append('roles',dict(role='Rehab Audit Exporter'));account.save(ignore_permissions=True)
        frappe.db.commit();nonce=uuid.uuid4().hex[:8]
        def save(module,kind,data):
            value=A.command(module,kind,'save',str(uuid.uuid4()),data={'title':'QA-V11-AUDIT-'+kind+'-'+nonce,'company':f['company'],**data});frappe.db.commit();return value
        def act(value,action,**kwargs):
            result=A.command(value['result']['module'],value['result']['kind'],action,str(uuid.uuid4()),name=value['name'],expected_version=value['version'],**kwargs);frappe.db.commit();return result
        rule=save('04','rule',dict(domain='排程',configuration={'max_per_day':3},test_cases=[dict(name='【演示】允许样例',input={'count':1,'qa_private_input':'QA_PRIVATE_INPUT_MARKER'},expected='Allow'),dict(name='【演示】失败样例',input={'count':4},expected='Allow')]))
        rule=act(rule,'simulate')
        item_group=frappe.db.get_value('Item Group',{'is_group':0},'name')
        imported=save('03','dictionary_import',dict(rows=[dict(code='',label='=2+2'),dict(code='QA-V11-AUDIT-'+nonce,label='QA_VALID_LABEL_'+nonce,duration=20,item_code='QA-V11-AUDIT-ITEM-'+nonce,item_group=item_group)]))
        imported=act(imported,'preview')
        assert [r['valid'] for r in imported['result']['result']['preview']]==[False,True]
        frappe.set_user(f['users']['doctor']['user'])
        assert 'Rehab Security Reviewer' not in frappe.get_roles();yes('result export is tested with clinical authority and independent output role only')
        exports=[]
        for value,expected_count in ((rule,2),(imported,1)):
            kwargs=dict(module=value['result']['module'],name=value['name'],expected_version=value['version'],purpose='【演示】核对本版模拟或导入异常结果',request_id=str(uuid.uuid4()))
            reject(lambda:X.export_record(**{**kwargs,'expected_version':'stale'}),'result export rejects stale '+value['result']['kind']+' source version')
            exported=X.export_record(**kwargs);frappe.db.commit();exports.append((value,exported))
            assert X.export_record(**kwargs)==exported and A.receipt(kwargs['request_id'])['receipt']['name']==exported['name'];yes('result output recovers the exact '+value['result']['kind']+' receipt')
            X.download(exported['name']);content=frappe.local.response.filecontent
            output=list(csv.DictReader(io.StringIO(content.decode('utf-8-sig'))))
            assert len(output)==expected_count and b'QA_PRIVATE_INPUT_MARKER' not in content;yes('result output contains only bounded '+value['result']['kind']+' result columns')
            if value['result']['kind']=='dictionary_import':assert output[0]['label']=="'=2+2" and ('QA_VALID_LABEL_'+nonce).encode() not in content;yes('dictionary output excludes valid rows and escapes spreadsheet formulas')
            reject(lambda:A.command('03','dictionary_import','save',kwargs['request_id'],data=dict(title='QA-V11-AUDIT-collision',company=f['company'])),'output request cannot be reused by another management command')
        frappe.set_user('Administrator')
        common_request=str(uuid.uuid4());created=A.command('01','organization','save',common_request,data=dict(title='QA-V11-AUDIT-collision-'+nonce,company=f['company'],target_doctype='Medical Department',label='QA collision'));frappe.db.commit()
        reject(lambda:X.export_record('04',rule['name'],rule['version'],'【演示】跨入口同请求号须拒绝',common_request),'management request cannot be reused by result export')
        # An event whose scope is held only by its retained source must preserve
        # that same scope in projection, output, recovery and download.
        expired=frappe.db.get_value(EVENT,{'record':f['expired_output'],'action':'Expired'},'name');assert expired
        with controlled():
            orphan=frappe.get_doc(dict(doctype=EVENT,module_code='06',kind='audit_probe',action='QA retained before-only event',actor='Administrator',request_id=str(uuid.uuid4()),before_json=canonical({'company':f['company'],'status':'Before'}),after_json=canonical({'status':'After'}))).insert(ignore_permissions=True)
            forbidden=frappe.get_doc(dict(doctype=EVENT,module_code='06',kind='audit_probe',action='QA unrelated institution event',actor='Administrator',request_id=str(uuid.uuid4()),before_json='{}',after_json=canonical({'company':'QA-V11-NO-AUTHORIZED-COMPANY','status':'After'}))).insert(ignore_permissions=True)
        frappe.db.commit();frappe.set_user(f['users']['security']['user'])
        assert X.read('admin_events',expired)['company']==f['company'];yes('linked event projection retains actual source institution when JSON omits it')
        assert X.read('admin_events',orphan.name)['company']==f['company'] and any(r['name']==orphan.name for r in X.listing('admin_events',search=orphan.name,company=f['company'])['rows']);yes('retained before-only orphan event remains institution-filterable')
        reject(lambda:X.read('admin_events',forbidden.name),'auditor cannot read unrelated orphan institution event')
        event=X.read('admin_events',expired);exported=X.export_evidence('admin_events',expired,event['modified'],'【演示】机构审计员保留来源范围',str(uuid.uuid4()));frappe.db.commit()
        assert A.receipt(exported['request_id'])['receipt']['name']==exported['name'];X.download(exported['name']);yes('institution auditor can recover and download own correctly scoped expiry evidence')
        frappe.set_user('Administrator')
        uncommitted=A.command('01','organization','save',str(uuid.uuid4()),data=dict(title='QA-V11-AUDIT-uncommitted-'+nonce,company=f['company']))
        before_count=frappe.db.count(EVENT,{'actor':'Administrator','action':'Permission Denied'})
        with patch.object(frappe.local,'form_dict',frappe._dict(cmd='rehab.admin_v11_audit.download'),create=True):
            X.record_denied_response(SimpleNamespace(status_code=403),SimpleNamespace(path='/api/method'))
        assert not frappe.db.exists(RECORD,uncommitted['name']) and frappe.db.count(EVENT,{'actor':'Administrator','action':'Permission Denied'})==before_count+1;yes('cmd-style refusal audit rolls back earlier partial writes before committing metadata')
        frappe.set_user(f['users']['ops']['user'])
        from rehab.patient_center_api import get_profile
        reject(lambda:get_profile('QA_UNAUTHORIZED_PATIENT_MARKER'),'operations-only account cannot read a clinical patient profile')
        clinical_before=frappe.db.count(EVENT,{'actor':frappe.session.user,'action':'Permission Denied'})
        with patch.object(frappe.local,'form_dict',frappe._dict(cmd='rehab.patient_center_api.get_profile',patient='QA_UNAUTHORIZED_PATIENT_MARKER',clinical_notes='QA_PRIVATE_CLINICAL_MARKER'),create=True):
            X.record_denied_response(SimpleNamespace(status_code=403),SimpleNamespace(path='/api/method'))
        denial=frappe.get_all(EVENT,filters={'actor':frappe.session.user,'action':'Permission Denied'},fields=['after_json','kind'],order_by='creation desc',limit_page_length=1)[0]
        snapshot=json.loads(denial.after_json)
        assert frappe.db.count(EVENT,{'actor':frappe.session.user,'action':'Permission Denied'})==clinical_before+1 and denial.kind=='access_denial' and snapshot['method']=='rehab.patient_center_api.get_profile'
        assert snapshot['authorization_snapshot']['actor']==frappe.session.user and 'Rehab Operations Engineer' in snapshot['authorization_snapshot']['roles'] and 'QA_UNAUTHORIZED_PATIENT_MARKER' not in denial.after_json and 'QA_PRIVATE_CLINICAL_MARKER' not in denial.after_json
        yes('clinical read denial retains real authority metadata without unauthorized target or clinical payload')
        (O/'admin-v11-audit-qa-results.json').write_text(json.dumps(dict(passed=len(passed),failed=0,checks=passed),ensure_ascii=False,indent=2))
        print('ADMIN_V11_AUDIT_RESULT '+str(len(passed))+' passed 0 failed',flush=True)
    finally:
        frappe.db.rollback();frappe.set_user('Administrator')
        for name,roles in role_backups.items():
            account=frappe.get_doc('User',name);account.set('roles',[dict(role=role) for role in roles]);account.save(ignore_permissions=True)
        frappe.db.commit();frappe.destroy()

if __name__=='__main__':main()
