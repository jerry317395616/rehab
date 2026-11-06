"""Isolated real consent/revision flows; synthetic CA only in process memory."""
import json,traceback
from pathlib import Path
from uuid import uuid4
from datetime import timedelta
from urllib.parse import unquote
from unittest.mock import patch
import frappe,rehab
from frappe.utils import now_datetime
O=Path('/home/zyd/frappe/operations/rehab-v10-20261106')
assert Path(rehab.__file__).resolve().is_relative_to(O/'candidate')
frappe.init('test_rehab_v10_20261106');frappe.connect();checks=[]

def check(label,ok=True):
    assert ok,label
    checks.append(label);print('PASS',label,flush=True)

def switch(user):
    frappe.set_user(user);frappe.local.session.data.csrf_token='v10-qa-only'

def denied(fn):
    save='deny_'+uuid4().hex[:12];frappe.db.savepoint(save)
    try:fn()
    except (frappe.PermissionError,frappe.ValidationError,frappe.AuthenticationError):
        frappe.db.rollback(save_point=save);frappe.clear_messages();return True
    raise AssertionError('Expected request to be rejected')

class SyntheticProvider:
    def __init__(self,verified=True):self.verified=verified
    def sign(self,p):return dict(status='Succeeded',verified=True,document_digest=p['document_digest'],signer=p['signer'],provider_request='QA-SYNTHETIC-'+p['request'],certificate_subject='QA synthetic certificate, NOT hospital CA',certificate_serial='QA-SYNTHETIC-ONLY',verification_time=str(now_datetime()),signature_digest='QA-NOT-CRYPTOGRAPHIC')
    def verify(self,p):
        response=dict(p['evidence']['provider_response']);response.update(verified=self.verified,verification_time=str(now_datetime()));return response

try:
    assert frappe.conf.db_name=='test_rehab_v10_20261106' and frappe.conf.pause_scheduler and frappe.conf.mute_emails
    from rehab import document_v10_api as A,document_v10_documents as D,document_v10_store as S,document_v10_signing as G,document_v10_terminal as T,document_v10_sources as Src,consent_api as C,clinical_v8_reports as R
    from rehab.assessment_rules import digest
    f=json.loads(Path('/home/zyd/frappe/operations/rehab-discharge-20261102/v9-treatment-fixture.json').read_text())
    switch('Administrator');assert frappe.db.get_value('Patient',f['patient'],'patient_name').startswith('【演示】')
    cmd=lambda action,data:A.command(action,str(uuid4()),data)
    def submit(name):
        d=S.read(name);return cmd('document_submit',dict(name=name,expected_modified=str(d.modified),confirmed=True,signers=[dict(user='Administrator',role='Physician')],patient_required=True))
    def terminal(name,mode='patient'):
        switch('Administrator');data=dict(name=name,expected_modified=str(S.read(name).modified),identity_confirmed=True,identity_method='【演示】隔离QA核验',identity_reference='【演示】仅软件测试',mode=mode)
        if mode=='proxy':data['proxy']=dict(name='【演示】独立临床代理人',identity='QA-IDENTITY',relationship='QA关系',basis='【演示】本次临床代理核验',expires_at=str(now_datetime()+timedelta(minutes=5)),scope='仅本次文书',confirmed=True)
        return unquote(cmd('terminal_open',data)['terminal_url'].split('#token=',1)[1])
    ink=[dict(points=[dict(x=.1,y=.2,t=0),dict(x=.4,y=.6,t=1),dict(x=.7,y=.2,t=2)])]
    def capture(name,mode='patient'):
        token=terminal(name,mode);switch('Guest');value=T.capture(token,str(uuid4()),ink,True);T.close(token);switch('Administrator');return value
    def sign_all(name):
        switch('Administrator');chain=G.progress(S.read(name))['chain']
        for row in chain:
            if row.get('user'):
                switch(row['user']);d=S.read(name)
                with patch('rehab.document_v10_signing.provider',return_value=SyntheticProvider()):cmd('sign_request',dict(name=name,expected_modified=str(d.modified),expected_digest=d.content_digest,confirmed=True))
        switch('Administrator')

    body_text='【演示】医院独立审核的告知模板正文 '+uuid4().hex
    tpl=C.create_template(f['company'],'QA-V10-CONSENT-'+uuid4().hex[:8],1,dict(title='【演示】V10真实模板流程',purpose='ClinicalConsent',body=body_text,parties=['Patient','Physician']))
    template_name=tpl['template']['name'];template_digest=tpl['template']['content_digest']
    check('native template is initially draft',tpl['template']['status']=='Draft')
    check('native template rejects author self review assignment',denied(lambda:C.submit_template(template_name,template_digest,'Administrator')))
    reviewer=f['users']['doctor']['user'];C.submit_template(template_name,template_digest,reviewer)
    check('native template cannot be approved by its author',denied(lambda:C.review_template(template_name,template_digest,'Publish','QA')))
    switch(reviewer);published=C.review_template(template_name,template_digest,'Publish','【演示】独立医院模板审核');switch('Administrator')
    check('native independent template review publishes',published['template']['status']=='Published')
    options=D.preview('templates',dict(company=f['company']))['rows']
    check('UI templates include exact native published purpose/version',any(r['template']['name']==template_name and r['template']['purpose']=='ClinicalConsent' for r in options))
    order=f['v9_order'];source=Src.read_source('Rehab Order',order,f['patient'],f['encounter'],f['episode'])
    minimal=dict(kind='Consent',patient=f['patient'],encounter=f['encounter'],episode=f['episode'],content={})
    name=cmd('document_save',minimal)['name'];check('incomplete consent can be saved as a draft',S.read(name).status=='Draft')
    check('incomplete consent cannot be submitted',denied(lambda:submit(name)))
    content=dict(occurred_at=str(now_datetime()),participants='【演示】QA参与人',activity='【演示】本次医嘱告知',notice='【演示】已说明目的',risks='【演示】已说明风险与替代',response='【演示】已理解',template=template_name,template_version='1',read_confirmed=True,activity_source=dict(doctype='Rehab Order',name=order))
    def save(name,value):return cmd('document_save',dict(minimal,name=name,expected_modified=str(S.read(name).modified),content=value))
    save(name,dict(content,template_version='999'));check('consent rejects invented template version',denied(lambda:submit(name)))
    save(name,content)
    d=S.read(name);check('template physician responsibility cannot be replaced by generic clinician',denied(lambda:cmd('document_submit',dict(name=name,expected_modified=str(d.modified),confirmed=True,signers=[dict(user='Administrator',role='Clinician')],patient_required=True))))
    submit(name);d=S.read(name)
    check('submitted consent freezes native template digest',S.value(d)['template_digest']==template_digest)
    check('staff preview contains full reviewed template body',any(s['text']==body_text for s in D.detail(name)['sections']))
    check('activity reference freezes exact native source digest',S.value(d)['activity_source']['digest']==source['digest'])
    # Deliberate tamper injection affects only the isolated test DB and is rolled
    # back immediately; it tests the live source digest rather than a stub reader.
    frappe.db.savepoint('activity_mutation')
    original=frappe.db.get_value('Rehab Order',order,'clinical_notes') or ''
    frappe.db.set_value('Rehab Order',order,'clinical_notes',original+'【演示】QA原活动变化')
    check('changed real native activity blocks pending consent',denied(lambda:G.current(S.read(name))))
    frappe.db.rollback(save_point='activity_mutation')
    sign_all(name)
    token_patient=terminal(name);switch('Guest');view=T.get_session(token_patient)
    check('isolated Guest receives reviewed template text',any(s['text']==body_text for s in view['sections']))
    token_proxy=terminal(name,'proxy');switch('Guest')
    check('proxy opening revokes previous patient capability',denied(lambda:T.get_session(token_patient)))
    check('proxy view identifies separate signing mode',T.get_session(token_proxy)['mode']=='proxy')
    receipt=T.capture(token_proxy,str(uuid4()),ink,True);T.close(token_proxy);switch('Administrator')
    check('proxy capture is separate non CA evidence',S.value(S.read(receipt['receipt']))['mode']=='proxy' and not S.value(S.read(receipt['receipt']))['signature_verified'])
    check('patient branch cannot duplicate completed proxy capture',denied(lambda:terminal(name)))
    check('native consent chain complete with synthetic CA labelled only',G.progress(S.read(name))['signature_status']=='Complete')
    evidence=G.related(S.read(name),{'SignatureEvidence'})[0];evidence_digest=evidence.content_digest
    with patch('rehab.document_v10_signing.provider',return_value=SyntheticProvider(False)):failed=cmd('sign_verify',dict(name=name,evidence=evidence.name))
    check('negative real-shaped verification appends a failed result',failed['status']=='Failed' and G.progress(S.read(name))['signature_status']=='Failed')
    check('failed verification blocks archive',denied(lambda:cmd('archive_send',dict(name=name,expected_modified=str(S.read(name).modified),confirmed=True))))
    unknown=cmd('sign_verify',dict(name=name,evidence=evidence.name));check('unconfigured verification is unknown and not successful',unknown['status']=='Unknown' and not G.progress(S.read(name))['permissions']['archive'])
    with patch('rehab.document_v10_signing.provider',return_value=SyntheticProvider()):verified=cmd('sign_verify',dict(name=name,evidence=evidence.name))
    check('later bound verification restores chain without rewriting original signature',verified['verified'] and S.read(evidence.name).content_digest==evidence_digest and len(G.related(S.read(name),{'SignatureVerification'}))==3)
    req=G.related(S.read(name),{'SignatureRequest'})[-1];before=req.content_digest
    cmd('sign_query',dict(name=name,request_name=req.name));check('successful signature query leaves frozen receipt unchanged',S.read(req.name).content_digest==before)
    revision=cmd('document_revise',dict(name=name,expected_modified=str(S.read(name).modified),reason='【演示】新一轮告知'))['name'];draft=S.value(S.read(revision))
    check('consent revision strips derived immutable snapshot and signature material',not ({'template_snapshot','template_digest','signers','patient_required'}&set(draft)) and 'digest' not in draft['activity_source'] and draft['read_confirmed'] is False)
    save(revision,dict(content,notice='【演示】新版本重新告知'));submit(revision)
    check('consent revision can save and resubmit with a fresh snapshot',S.read(revision).previous_record==name and S.value(S.read(revision))['template_snapshot']['body']==body_text)
    withdrawn_token=terminal(revision);C.withdraw_template(template_name,'【演示】QA撤回模板阻断')
    switch('Guest');check('withdrawn native template invalidates already opened terminal',denied(lambda:T.get_session(withdrawn_token)));switch('Administrator')
    check('withdrawn template blocks staff signing',denied(lambda:cmd('sign_request',dict(name=revision,expected_modified=str(S.read(revision).modified),expected_digest=S.read(revision).content_digest,confirmed=True))))
    history=D.detail(name);check('withdrawn template preserves readable frozen historical body',not history['fresh'] and any(s['text']==body_text for s in history['sections']))

    # Genuine ReportChange request -> independent review -> new V10 version.
    choices=frappe.get_all('Rehab Assessment Task',filters={'patient':f['patient'],'docstatus':1,'status':'Completed'},pluck='name',order_by='modified desc',limit_page_length=100)
    task=None
    for candidate in choices:
        try:
            s=Src.read_source('Rehab Assessment Task',candidate)
            if s['encounter_key']==f['encounter'] and R.marker(candidate)['status']=='Current':task=candidate;original_source=s;break
        except (frappe.PermissionError,frappe.ValidationError):frappe.clear_messages()
    assert task,'No current complete isolated assessment fixture'
    original_index=cmd('document_freeze',dict(source=dict(doctype='Rehab Assessment Task',name=task),expected_digest=original_source['digest']))['name']
    sign_all(original_index);capture(original_index)
    application=cmd('document_revise',dict(name=original_index,expected_modified=str(S.read(original_index).modified),reason='【演示】报告正文修订'))['name']
    native=R.command('report_request_change',dict(source=task,content=dict(change_type='Revision',reason='【演示】修订原因',facts='【演示】已核对实际事实',occurred_at=str(now_datetime()),conclusion='【演示】修订后真实独立结论')),str(uuid4()))[0]['name']
    before_review=Src.read_source('Rehab Clinical Workspace',native)
    check('unreviewed ReportChange cannot freeze a replacement body',denied(lambda:cmd('document_freeze',dict(source=dict(doctype='Rehab Clinical Workspace',name=native),expected_digest=before_review['digest']))))
    v=S.V8.read(native);R.command('report_submit_change',dict(name=native,expected_modified=str(v.modified),reviewer=reviewer,note='【演示】独立审核'),str(uuid4()))
    switch(reviewer);v=S.V8.read(native);impact=R.preview('impact',dict(name=task));R.command('report_review',dict(name=native,expected_modified=str(v.modified),decision='approve',note='【演示】批准具体更正',token=impact['token']),str(uuid4()));switch('Administrator')
    amended=Src.read_source('Rehab Clinical Workspace',native);new_index=cmd('document_freeze',dict(source=dict(doctype='Rehab Clinical Workspace',name=native),expected_digest=amended['digest']))['name']
    old=S.read(original_index);new=S.read(new_index)
    check('approved ReportChange materializes same-root next document version',new.root_record==old.root_record and new.previous_record==old.name and new.revision==old.revision+1)
    check('revision keeps original anchor and binds effective source separately',new.source_doctype=='Rehab Assessment Task' and new.source_name==task and S.value(new)['effective_source']['name']==native)
    check('new version has actual corrected source text and no inherited signatures',any(s['text']=='【演示】修订后真实独立结论' for s in D.detail(new.name)['sections']) and not G.related(new,{'SignatureEvidence','PatientCapture'}))
    check('revision request links resulting version and completes',S.read(application).status=='Completed' and S.value(S.read(application))['result_document']==new.name)
    check('repeat source freeze reuses correct new version',cmd('document_freeze',dict(source=dict(doctype='Rehab Clinical Workspace',name=native),expected_digest=amended['digest']))['name']==new.name)
    check('old signed source cannot be used as current after replacement',denied(lambda:G.current(S.read(old.name))))
    check('old source signatures still remain independently readable',bool(G.related(S.read(old.name),{'SignatureEvidence'})))
    frappe.db.savepoint('legacy_scope')
    frappe.db.set_value('Rehab Assessment Task',task,dict(inpatient_record=None,patient_encounter=None))
    check('source without explicit visit is inaccessible',denied(lambda:Src.read_source('Rehab Assessment Task',task)))
    missing=D.detail(old.name);check('existing unavailable index reveals no snapshot body',missing['unavailable'] and not missing['sections'] and not missing['content'])
    queue=A.queue('01',dict(patient=f['patient'],encounter=f['encounter']),1);check('legacy missing-visit source does not crash whole queue',isinstance(queue['rows'],list))
    frappe.db.rollback(save_point='legacy_scope')
    frappe.db.commit()
    (O/'v10-consent-extended-fixture.json').write_text(json.dumps(dict(consent=name,consent_revision=revision,template=template_name,index=original_index,index_revision=new_index,report_change=native,checks=len(checks),provider='SYNTHETIC IN MEMORY ONLY; no provider configuration written')))
    print('V10_CONSENT_EXTENDED_QA_OK '+str(len(checks)))
except Exception:
    frappe.db.rollback();traceback.print_exc();raise
finally:frappe.destroy()
