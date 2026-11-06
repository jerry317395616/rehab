"""Real isolated source/version/terminal/output tests; synthetic provider responses only in-memory."""
import json,traceback
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit,parse_qs,unquote
from unittest.mock import patch
import frappe,rehab
from frappe.utils import now_datetime
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect()
checks=[]
def check(label,value=True):
    assert value,label
    checks.append(label);print('PASS',label,flush=True)
def switch(user):
    frappe.set_user(user);frappe.local.session.data.csrf_token='v10-qa-only'
def denied(fn):
    marker='deny_'+uuid4().hex[:10];frappe.db.savepoint(marker)
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError,frappe.AuthenticationError):
        frappe.db.rollback(save_point=marker);frappe.clear_messages();return True
    raise AssertionError('Expected rejected request')
class FixtureProvider:
    def sign(self,payload):return dict(status='Succeeded',verified=True,document_digest=payload['document_digest'],signer=payload['signer'],provider_request='QA-IN-MEMORY-'+payload['request'],certificate_subject='QA synthetic operator',certificate_serial='QA-NOT-A-REAL-CERTIFICATE',verification_time=str(now_datetime()),signature_digest='QA-SYNTHETIC')
    def send(self,payload):return dict(status='Succeeded',document_digest=payload['document_digest'],package_digest=payload['package_digest'],provider_request='QA-IN-MEMORY-'+payload['request'],archive_id='QA-SYNTHETIC-ARCHIVE',received_at=str(now_datetime()))
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import document_v10_api as A,document_v10_store as S,document_v10_documents as D,document_v10_signing as G,document_v10_terminal as T,document_v10_output as Out
    f=json.loads(Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json').read_text())
    switch('Administrator');assert frappe.db.get_value('Patient',f['patient'],'patient_name').startswith('【演示】')
    cmd=lambda action,data,key=None:A.command(action,key or str(uuid4()),data)
    payload=dict(kind='Communication',patient=f['patient'],encounter=f['encounter'],episode=f['episode'],content=dict(occurred_at=str(now_datetime()),communication_target='【演示】测试沟通对象',participants='【演示】工程核验参与人',body='【演示】仅软件验收，不是临床沟通。',activity='【演示】工程核验',response='【演示】核验响应'))
    key=str(uuid4());saved=cmd('document_save',payload,key);name=saved['name'];check('source communication draft created',S.read(name).status=='Draft')
    check('same operation reuses source receipt',cmd('document_save',payload,key)['operation']==saved['operation'])
    check('same key cannot change document',denied(lambda:cmd('document_save',dict(payload,content=dict(payload['content'],body='changed')),key)))
    doc=S.read(name);submit=dict(name=name,expected_modified=str(doc.modified),confirmed=True,signers=[dict(user='Administrator',role='Clinician')],patient_required=True)
    cmd('document_submit',submit);doc=S.read(name);check('source frozen pending signature',doc.status=='Pending Signature')
    check('submitted body rejects direct overwrite',denied(lambda:cmd('document_save',dict(payload,name=name,expected_modified=str(doc.modified)))))
    signing=dict(name=name,expected_modified=str(doc.modified),expected_digest=doc.content_digest,confirmed=True)
    unavailable=cmd('sign_request',signing);check('actual unavailable CA remains unsigned',unavailable['status']=='Not Configured' and G.progress(doc)['signature_status']!='Complete')
    with patch('rehab.document_v10_signing.provider',return_value=FixtureProvider()):signed=cmd('sign_request',signing)
    check('synthetic provider fixture bound to exact version',signed['status']=='Succeeded')
    check('staff signature does not complete required patient confirmation',G.progress(S.read(name))['signature_status']!='Complete')
    terminal=cmd('terminal_open',dict(name=name,expected_modified=str(S.read(name).modified),identity_confirmed=True,identity_method='【演示】测试身份核验',identity_reference='【演示】QA only',mode='patient'))
    token=unquote(terminal['terminal_url'].split('#token=',1)[1]);frappe.db.commit()
    check('staff session cannot impersonate patient terminal',denied(lambda:T.get_session(token)))
    switch('Guest');session=T.get_session(token);check('terminal contains only one document',session['name']==name and 'chain' not in session and 'patient' not in session)
    check('blank stroke blocked',denied(lambda:T.capture(token,str(uuid4()),[],True)))
    check('unchecked intention blocked',denied(lambda:T.capture(token,str(uuid4()),[dict(points=[dict(x=.1,y=.1,t=0),dict(x=.3,y=.3,t=1)])],False)))
    capture_key=str(uuid4());receipt=T.capture(token,capture_key,[dict(points=[dict(x=.1,y=.1,t=0),dict(x=.3,y=.4,t=1),dict(x=.6,y=.2,t=2)])],True)
    check('patient capture explicitly non CA',receipt['evidence_type']=='非CA手写确认')
    check('duplicate terminal capture returns same receipt',T.capture(token,capture_key,[],True)['receipt']==receipt['receipt'])
    T.close(token);check('closed capability cannot read original body',denied(lambda:T.get_session(token)));frappe.db.commit()
    switch('Administrator');doc=S.read(name);check('independent required chain now complete',G.progress(doc)['signature_status']=='Complete')
    check('other patient proxy branch cannot add second capture',denied(lambda:cmd('terminal_open',dict(name=name,expected_modified=str(doc.modified),identity_confirmed=True,identity_method='QA',identity_reference='QA',mode='patient'))))
    unavailable=cmd('archive_send',dict(name=name,expected_modified=str(doc.modified),confirmed=True));check('unconfigured archive not marked archived',unavailable['status']=='Not Configured')
    cmd('archive_repair',dict(name=name,request_name=unavailable['request_name'],expected_digest=doc.content_digest))
    with patch('rehab.document_v10_signing.provider',return_value=FixtureProvider()):archived=cmd('archive_send',dict(name=name,expected_modified=str(doc.modified),confirmed=True))
    check('synthetic receipt binds archive to original digest',archived['status']=='Archived')
    output=cmd('document_export',dict(name=name,expected_modified=str(doc.modified),mode='export',mask='code_only',purpose='【演示】受控下载验证',format='html'));Out.download(output['output'])
    check('actual generated output downloads',frappe.local.response.filecontent.startswith(b'<!DOCTYPE html>'))
    fresh=dict(name=name,expected_modified=str(doc.modified),reason='【演示】测试独立新版本')
    revision=cmd('document_revise',fresh);check('new revision retains original',revision['name']!=name and S.read(revision['name']).previous_record==name)
    check('repeat revision reuses existing draft',cmd('document_revise',fresh)['name']==revision['name'])
    check('new revision has no inherited evidence',G.progress(S.read(revision['name']))['chain']==[])
    # Give a dedicated reader an explicit other-patient scope; role alone is not
    # evidence that an existing fixture identity is unauthorized to this patient.
    other=frappe.get_doc(dict(doctype='Patient',first_name='【演示】V10授权隔离'+uuid4().hex[:8],sex='Male')).insert(ignore_permissions=True)
    denied_user='qa_v10_doc_denied_'+uuid4().hex[:8]+'@example.invalid'
    frappe.get_doc(dict(doctype='User',email=denied_user,first_name='【演示】V10限制调阅人',enabled=1,user_type='System User',send_welcome_email=0,roles=[dict(role='Rehab Physician')])).insert(ignore_permissions=True)
    frappe.get_doc(dict(doctype='User Permission',user=denied_user,allow='Patient',for_value=other.name,apply_to_all_doctypes=1)).insert(ignore_permissions=True)
    frappe.db.commit();frappe.clear_cache(user=denied_user)
    switch(denied_user);check('unauthorized document denied',denied(lambda:D.detail(name)));check('unauthorized output denied',denied(lambda:Out.download(output['output'])))
    switch('Administrator')
    queue=A.queue('01',dict(patient=f['patient'],encounter=f['encounter']),1);check('document center aggregates real source records',len(queue['rows'])>0)
    (O/'v10-documents-fixture.json').write_text(json.dumps(dict(document=name,revision=revision['name'],output=output['output'],patient=f['patient'],encounter=f['encounter'],episode=f['episode'],checks=len(checks))))
    frappe.db.commit();print('V10_DOCUMENT_QA_OK '+str(len(checks)))
except Exception:
    frappe.db.rollback();traceback.print_exc();raise
finally:frappe.destroy()
