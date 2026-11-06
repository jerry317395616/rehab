"""Real isolated native-wrapper outputs and provider transaction retry identity."""
import json,traceback
from datetime import timedelta
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import frappe,rehab
from frappe.utils import now_datetime
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();checks=[]
def check(label,value=True):
    assert value,label
    checks.append(label);print('PASS',label,flush=True)
class SyntheticProvider:
    """A keyed test external service; repeated keys represent one remote effect."""
    def __init__(self):self.sign_keys=[];self.archive_keys=[]
    def sign(self,p):
        self.sign_keys.append(p['request'])
        return dict(status='Succeeded',verified=True,document_digest=p['document_digest'],signer=p['signer'],provider_request='QA-SYNTHETIC-'+p['request'],certificate_subject='QA ONLY',certificate_serial='NOT-A-HOSPITAL-CERTIFICATE',verification_time=str(now_datetime()),signature_digest='QA-SYNTHETIC')
    def send(self,p):
        self.archive_keys.append(p['request'])
        return dict(status='Succeeded',document_digest=p['document_digest'],package_digest=p['package_digest'],provider_request='QA-SYNTHETIC-'+p['request'],archive_id='QA-SYNTHETIC-'+p['request'],received_at=str(now_datetime()))
try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import document_v10_api as A,document_v10_store as S,document_v10_signing as G,document_v10_sources as Src,document_v10_output as Out,document_v10_documents as D,clinical_v8_plans as P
    f=json.loads(Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json').read_text());extended=json.loads((O/'v10-consent-extended-fixture.json').read_text())
    frappe.set_user('Administrator');frappe.local.session.data.csrf_token='v10-qa-only'
    cmd=lambda action,data,request=None:A.command(action,request or str(uuid4()),data)
    name=cmd('document_save',dict(kind='Communication',patient=f['patient'],encounter=f['encounter'],episode=f['episode'],content=dict(occurred_at=str(now_datetime()),communication_target='【演示】测试沟通对象',participants='【演示】QA稳定请求',body='【演示】进程崩溃重试工程测试')))['name']
    d=S.read(name);cmd('document_submit',dict(name=name,expected_modified=str(d.modified),confirmed=True,signers=[dict(user='Administrator',role='Clinician')],patient_required=False));d=S.read(name)
    provider=SyntheticProvider();request=str(uuid4());sign_data=dict(name=name,expected_modified=str(d.modified),expected_digest=d.content_digest,confirmed=True)
    frappe.db.savepoint('before_external_sign')
    with patch('rehab.document_v10_signing.provider',return_value=provider):first=cmd('sign_request',sign_data,request)
    first_request=first['request_name'];first_key=provider.sign_keys[-1]
    # Model a process death after provider acceptance but before local commit.
    frappe.db.rollback(save_point='before_external_sign')
    with patch('rehab.document_v10_signing.provider',return_value=provider):second=cmd('sign_request',sign_data,request)
    check('sign retry after lost local transaction retains stable external key',first_request!=second['request_name'] and provider.sign_keys==[first_key,first_key] and len(set(provider.sign_keys))==1)
    check('stable signature key is persisted independently of business request id',S.value(S.read(second['request_name']))['external_request_key']==first_key and first_key!=second['request_name'])
    archive_request=str(uuid4());archive_data=dict(name=name,expected_modified=str(S.read(name).modified),confirmed=True)
    frappe.db.savepoint('before_external_archive')
    with patch('rehab.document_v10_signing.provider',return_value=provider):first_archive=cmd('archive_send',archive_data,archive_request)
    archive_key=provider.archive_keys[-1];frappe.db.rollback(save_point='before_external_archive')
    with patch('rehab.document_v10_signing.provider',return_value=provider):second_archive=cmd('archive_send',archive_data,archive_request)
    check('archive retry after lost local transaction retains stable external key',first_archive['request_name']!=second_archive['request_name'] and provider.archive_keys==[archive_key,archive_key])
    signature=S.read(second['request_name']);archive=S.read(second_archive['request_name']);immutable=(signature.content_digest,archive.content_digest)
    cmd('sign_query',dict(name=name,request_name=signature.name));cmd('archive_query',dict(name=name,request_name=archive.name))
    check('successful queries keep frozen signature and archive receipts immutable',immutable==(S.read(signature.name).content_digest,S.read(archive.name).content_digest))
    display=D.detail(name);check('displayed archived status preserves unchanged workflow fact',display['status']=='Archived' and display['workflow_status']=='Pending Signature' and S.read(name).status=='Pending Signature')
    signed=A.queue('01',dict(patient=f['patient'],encounter=f['encounter'],status='Signed',search=name),1);check('Signed filter uses independently complete signature chain',any(r['name']==name for r in signed['rows']))
    def output(name):
        doc=S.read(name);value=cmd('document_export',dict(name=name,expected_modified=str(doc.modified),mode='export',mask='code_only',format='html',purpose='【演示】原生来源输出权限验收'));Out.download(value['output']);return value
    report=output(extended['index_revision']);check('reviewed ReportChange wrapper produces downloadable actual HTML',frappe.local.response.filecontent.startswith(b'<!DOCTYPE html>'))
    source_task=S.read(extended['index_revision']).source_name
    summary=P.command('summary_save',dict(patient=f['patient'],encounter=f['encounter'],episode=f['episode'],content=dict(title='【演示】V10输出小结',functional_change='【演示】核对功能',goal_evaluation='【演示】核对目标',unfinished='【演示】后续安排',evidence=[dict(doctype='Rehab Assessment Task',name=source_task)])),str(uuid4()))[0]['name']
    native=S.V8.read(summary);P.command('summary_submit',dict(name=summary,patient=f['patient'],encounter=f['encounter'],episode=f['episode'],expected_modified=str(native.modified)),str(uuid4()))
    source=Src.read_source('Rehab Clinical Workspace',summary);index=cmd('document_freeze',dict(source=dict(doctype='Rehab Clinical Workspace',name=summary),expected_digest=source['digest']))['name']
    summary_output=output(index);check('native Summary wrapper produces downloadable actual HTML',b'V10' in frappe.local.response.filecontent)
    original_permission=frappe.has_permission
    def deny_original_export(doctype,ptype='read',*args,**kwargs):
        permission=kwargs.get('permission_type',ptype)
        if doctype=='Rehab Assessment Task' and permission=='export':return False
        return original_permission(doctype,ptype,*args,**kwargs)
    with patch('frappe.has_permission',side_effect=deny_original_export):
        check('summary cannot bypass original referenced assessment export permission',not G.export_allowed(S.read(index)))
        check('ReportChange cannot bypass original report export permission',not G.export_allowed(S.read(extended['index_revision'])))
    cases=frappe.get_all('Rehab Consent Case',pluck='name',order_by='creation desc',limit_page_length=200);case_source=None
    for candidate in cases:
        try:
            source=Src.read_source('Rehab Consent Case',candidate)
            if source['ready'] and source['patient_name'].startswith('【演示】'):case_source=source;break
        except (frappe.PermissionError,frappe.ValidationError):frappe.clear_messages()
    if not case_source:
        # Build an actual native patient grant and separately reviewed consent
        # rather than inserting a fake consent-case row.
        from rehab import consent_api as C,patient_portal_api as Portal
        from rehab.patient_portal_rules import ROLE,ACCESS
        from rehab.patient_portal_permissions import portal_account
        person=frappe.get_doc('Patient',f['patient']);assert person.patient_name.startswith('【演示】')
        portal=person.user_id
        if not portal or not portal_account(portal):
            portal='qa_v10_patient_'+uuid4().hex[:10]+'@example.invalid'
            frappe.get_doc(dict(doctype='User',email=portal,first_name='【演示】V10本人授权',enabled=1,user_type='Website User',send_welcome_email=0,roles=[dict(role=ROLE)])).insert(ignore_permissions=True)
            person.user_id=portal;person.save(ignore_permissions=True)
        grant_name=frappe.db.get_value(ACCESS,{'patient':person.name,'portal_user':portal,'company':f['company'],'status':'Active'},'name')
        if not grant_name:
            grant=Portal.create_access(person.name,f['company'],portal,f['users']['doctor']['user'],str((now_datetime()+timedelta(days=7)).date()),'【演示】原生本人身份核验',str(uuid4()),True)['access']
            frappe.set_user(portal);frappe.local.session.data.csrf_token='v10-qa-only';Portal.accept_consent(grant['name'],grant['consent_digest'],True);frappe.set_user('Administrator');frappe.local.session.data.csrf_token='v10-qa-only';grant_name=grant['name']
        template=C.create_template(f['company'],'QA-V10-NATIVE-OUTPUT-'+uuid4().hex[:8],1,dict(title='【演示】原生告知输出',purpose='ClinicalConsent',body='【演示】真实原生模板流程的告知正文',parties=['Patient','Physician']))['template']
        reviewer=f['users']['doctor']['user'];C.submit_template(template['name'],template['content_digest'],reviewer);frappe.set_user(reviewer);frappe.local.session.data.csrf_token='v10-qa-only';C.review_template(template['name'],template['content_digest'],'Publish','【演示】独立模板审核');frappe.set_user('Administrator');frappe.local.session.data.csrf_token='v10-qa-only'
        from rehab.consent_sources import source as native_consent_source
        order=None
        for candidate in (f['v9_order'],f['v8_order'],f['v9_execution_order']):
            try:native_consent_source('Rehab Order',candidate,'Administrator');order=candidate;break
            except (frappe.PermissionError,frappe.ValidationError):frappe.clear_messages()
        assert order,'No ready native order for consent fixture'
        case=C.issue(template['name'],'Rehab Order',order,grant_name,dict(Physician=reviewer),str(uuid4()))
        case_name=case.get('case',{}).get('name') or case.get('name')
        assert case_name,'Native case response missing name'
        case_source=Src.read_source('Rehab Consent Case',case_name)
        check('native consent output fixture uses real portal consent and independent template approval',case_source['ready'])
    consent_index=cmd('document_freeze',dict(source=dict(doctype='Rehab Consent Case',name=case_source['name']),expected_digest=case_source['digest']))['name']
    consent_output=output(consent_index);check('native Consent Case wrapper produces downloadable actual HTML',frappe.local.response.filecontent.startswith(b'<!DOCTYPE html>'))
    native_case=frappe.get_doc('Rehab Consent Case',case_source['name']);source_doctype=native_case.source_doctype
    from frappe.model.document import Document
    original_doc_permission=Document.has_permission
    def deny_consent_source(doc,ptype='read',*args,**kwargs):
        if doc.doctype==source_doctype and kwargs.get('permission_type',ptype)=='export':return False
        return original_doc_permission(doc,ptype,*args,**kwargs)
    with patch.object(Document,'has_permission',deny_consent_source):check('native consent output retains independent original source export gate',not G.export_allowed(S.read(consent_index)))
    frappe.db.commit();(O/'v10-output-request-fixture.json').write_text(json.dumps(dict(document=name,summary=index,report_output=report['output'],summary_output=summary_output['output'],consent_index=consent_index,checks=len(checks),provider='SYNTHETIC IN MEMORY ONLY')))
    print('V10_OUTPUT_REQUEST_QA_OK '+str(len(checks)))
except Exception:frappe.db.rollback();traceback.print_exc();raise
finally:frappe.destroy()
