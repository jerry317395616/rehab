"""Transactional QA on an isolated site, using real native policy/check fixtures."""
import json
import uuid
import frappe


def upload_evidence(record,expected):
    from io import BytesIO
    from types import SimpleNamespace
    from werkzeug.datastructures import FileStorage
    from reportlab.pdfgen.canvas import Canvas
    from rehab.billing_v11_files import upload
    old=getattr(frappe.local,'request',None);buffer=BytesIO();canvas=Canvas(buffer)
    canvas.drawString(20,20,'V11 QA original business: '+record);canvas.save()
    try:
        frappe.local.request=SimpleNamespace(files={'file':FileStorage(stream=BytesIO(buffer.getvalue()),filename='qa-evidence.pdf')},path='/api/method/rehab.billing_v11_files.upload')
        return upload(record,expected,str(uuid.uuid4()))
    finally:frappe.local.request=old


def evidence_checks(code,officer,reviewer,proof):
    """Real File ORM/hooks + current source permission, no mocked authorization."""
    from io import BytesIO
    from types import SimpleNamespace
    from werkzeug.datastructures import FileStorage
    from reportlab.pdfgen.canvas import Canvas
    from rehab import billing_v11_files as files
    from rehab import billing_v11_store as S
    old_request=getattr(frappe.local,'request',None)
    buffer=BytesIO();canvas=Canvas(buffer);canvas.drawString(20,20,'Explicit V11 QA evidence');canvas.save();data=buffer.getvalue()
    request=str(uuid.uuid4())
    def upload(req=request,content=data):
        frappe.local.request=SimpleNamespace(files={'file':FileStorage(stream=BytesIO(content),filename='qa-'+request+'.pdf')},path='/api/method/rehab.billing_v11_files.upload')
        return files.upload(code['name'],code['modified'],req)
    def rejected(label,fn,kind=frappe.PermissionError):
        try:fn()
        except kind:proof.append(label)
        else:raise AssertionError(label)
    try:
        first=upload();second=upload()
        assert first['file']==second['file'] and files.receipt(request)['file']==first['file'];proof.append('Private PDF upload and retry create one immutable File')
        file=files.authorized_file(first['file'])
        assert file.is_private and not files.permission(file);proof.append('Generic File read rejected while controlled source download allowed')
        rejected('Same upload request cannot change bytes',lambda:upload(content=data+b'\n'),frappe.ValidationError)
        file.is_private=0
        rejected('Evidence cannot become public',lambda:file.save(ignore_permissions=True))
        file=frappe.get_doc('File',first['file']);file.attached_to_name=code['name']
        rejected('Evidence cannot be moved to another record',lambda:file.save(ignore_permissions=True))
        file=frappe.get_doc('File',first['file'])
        frappe.local.request=SimpleNamespace(path=file.file_url)
        rejected('Physical PDF URL bypass denied',files.guard)
        rejected('Duplicate physical File alias denied',lambda:frappe.get_doc(dict(doctype='File',file_name='copy.pdf',file_url=file.file_url,is_private=1)).insert(ignore_permissions=True))
        frappe.set_user(reviewer)
        assert files.authorized_file(first['file']).name==first['file'];proof.append('Independent reviewer can read evidence through current source scope')
        rejected('Review-only user cannot upload into maintenance draft',lambda:upload(str(uuid.uuid4())))
        assert files.receipt(request)['found'] is False;proof.append('Upload receipt is actor-specific')
        frappe.set_user(officer)
        point='qa_insurance_revoke';frappe.db.savepoint(point)
        try:
            frappe.db.delete('Has Role',{'parent':officer,'role':'Rehab Insurance Officer'})
            rejected('Role revocation blocks old attachment download',lambda:files.authorized_file(first['file']))
            rejected('Role revocation blocks old attachment receipt',lambda:files.receipt(request))
        finally:frappe.db.rollback(save_point=point)
        assert files.authorized_file(first['file']).name==first['file'];proof.append('Restored source grant reauthorizes original evidence')
        return first
    finally:frappe.local.request=old_request;frappe.set_user(officer)


def run(company, officer, reviewer, policy, check):
    if not any(x in frappe.local.site.lower() for x in ('qa','test')):
        raise RuntimeError('Insurance QA requires an isolated qa/test site.')
    from rehab import billing_v11_api as api
    from rehab import billing_v11_store as S
    actor=frappe.session.user;proof=[]
    baseline=frappe.get_doc('Rehab Insurance Policy',policy)
    frozen=baseline.content_json
    p=json.loads(frozen)
    if p['company']!=company:raise ValueError('Fixture company mismatch')
    frappe.db.savepoint('billing_insurance_qa')
    def call(action,data):return api.command(action,str(uuid.uuid4()),data)
    def expect(label,condition):
        if not condition:raise AssertionError(label)
        proof.append(label)
    try:
        frappe.set_user(officer)
        from rehab.billing_v11_policy import roles
        expect('Insurance officer has no global clinical or IT role',not roles()&{'Rehab Manager','Rehab Auditor','Rehab Physician','Rehab Clinical Reviewer','System Manager'})
        from rehab.billing_v11_insurance import read_check
        read_check(check);proof.append('Professional-only role can read actual native check and full original sources')
        coding={k:p[k] for k in ('company','payor','jurisdiction','source_reference','valid_from','valid_to','catalog')}
        coding.update(title='QA V11 independent code mapping',source_version='QA isolated source version')
        point='qa_department_scope';frappe.db.savepoint(point)
        try:
            department=frappe.db.get_value('Rehab Treatment Task',frappe.db.get_value('Rehab Insurance Check',check,'source_name'),'department')
            frappe.get_doc(dict(doctype='User Permission',user=officer,allow='Medical Department',for_value=department,apply_to_all_doctypes=1)).insert(ignore_permissions=True)
            frappe.clear_cache(user=officer)
            try:call('insurance.code.save',dict(company=company,content=coding))
            except frappe.PermissionError:proof.append('Department-limited insurance role cannot configure institution-wide code')
            else:raise AssertionError('Department-only role configured whole company')
            read_check(check);proof.append('Department-limited insurance role retains original department check access')
        finally:frappe.db.rollback(save_point=point);frappe.clear_cache(user=officer)
        previous=frappe.db.get_value(S.RECORD,{'kind':'InsuranceCode','company':company,'status':'Published'},'name')
        code=call('insurance.code.save',dict(company=company,content=coding,previous=previous))
        expect('Code draft does not create a rule',code['kind']=='InsuranceCode' and 'policy' not in code['content'])
        code_file=evidence_checks(code,officer,reviewer,proof)
        code=call('insurance.code.submit',dict(name=code['name'],expected=code['modified'],reviewer=reviewer))
        try:call('insurance.code.review',dict(name=code['name'],expected=code['modified'],decision='approve',reason='QA self approval',confirmed=True))
        except frappe.PermissionError:proof.append('Self approval rejected')
        else:raise AssertionError('Self approval accepted')
        frappe.set_user(reviewer)
        code=call('insurance.code.review',dict(name=code['name'],expected=code['modified'],decision='approve',reason='QA source and code verified',confirmed=True))
        expect('Independent code approval',code['status']=='Published')
        frappe.set_user(officer)
        try:upload_evidence(code['name'],code['modified'])
        except frappe.ValidationError:proof.append('Published code cannot accept new maintenance attachments')
        else:raise AssertionError('Published code accepted maintenance upload')
        definition={k:p[k] for k in ('company','payor','jurisdiction','source_reference','valid_from','valid_to','review_due_on','rules')}
        definition['rules']=json.loads(json.dumps(definition['rules']))
        definition['rules'][0]['severity']='Block'
        scope=frappe.get_all('Rehab Insurance Scope',filters={'company':company,'status':'Published'},pluck='name',order_by='version desc',limit_page_length=1)[0]
        definition.update(title='QA V11 rule version',codes=[code['name']],scope_anchor=scope)
        invalid=dict(definition);invalid.pop('scope_anchor')
        try:call('insurance.rule.save',dict(company=company,content=invalid))
        except frappe.ValidationError:proof.append('New rule cannot publish into an unselected implicit scope')
        else:raise AssertionError('Missing explicit scope accepted')
        rule=call('insurance.rule.save',dict(company=company,content=definition))
        expect('Native runtime rule starts Draft',frappe.db.get_value('Rehab Insurance Policy',rule['content']['native_policy'],'status')=='Draft')
        trial=call('insurance.rule.trial',dict(name=rule['name'],expected=rule['modified'],checks=[check]))
        expect('Trial binds rule digest',trial['content']['rule_digest']==rule['content_digest'])
        expect('Trial preserves originals',frappe.db.get_value('Rehab Insurance Policy',policy,'content_json')==frozen)
        expect('Trial is not fee authorization',all(not r['billing_authorized'] for r in trial['content']['rows']))
        if any(r['changed'] for r in trial['content']['rows']):
            try:call('insurance.rule.submit',dict(name=rule['name'],expected=rule['modified'],reviewer=reviewer,trial=trial['name']))
            except frappe.ValidationError:proof.append('Unreviewed differences block publication')
            else:raise AssertionError('Unreviewed difference accepted')
            try:call('insurance.trial.disposition',dict(name=trial['name'],expected=trial['modified'],check=check,reason='QA wrong origin',plan='QA may not relink unrelated evidence',file=code_file['file'],reviewer=reviewer))
            except frappe.PermissionError:proof.append('Same-company evidence from another business cannot be relinked')
            else:raise AssertionError('Unrelated attachment accepted')
            file=upload_evidence(trial['name'],trial['modified'])
            plan=call('insurance.trial.disposition',dict(name=trial['name'],expected=trial['modified'],check=check,reason='QA stricter configured threshold',plan='QA retain blocking outcome; original evidence must be corrected',file=file['file'],reviewer=reviewer))
            frappe.set_user(reviewer)
            plan=call('insurance.disposition.review',dict(name=plan['name'],expected=plan['modified'],decision='approve',reason='QA independently retain stricter rule and original facts',confirmed=True))
            expect('Difference disposition independently approved',plan['status']=='Published')
            frappe.set_user(officer)
        rule=call('insurance.rule.submit',dict(name=rule['name'],expected=rule['modified'],reviewer=reviewer,trial=trial['name']))
        frappe.set_user(reviewer)
        rule=call('insurance.rule.review',dict(name=rule['name'],expected=rule['modified'],decision='approve',reason='QA trial and scope reviewed',confirmed=True))
        expect('Professional publication activates native policy',frappe.db.get_value('Rehab Insurance Policy',rule['content']['native_policy'],'status')=='Published')
        from rehab.insurance_case_sources import directory
        binding=next(b for b in json.loads(frappe.get_doc('Rehab Insurance Scope',scope).content_json)['bindings'] if b['payor']==p['payor'] and b['jurisdiction']==p['jurisdiction'])
        expect('Actual native scope selects the approved next family version',directory(binding,company,p['valid_from']).name==rule['content']['native_policy'])
        original=frappe.get_doc('Rehab Insurance Check',check);file=upload_evidence(check,str(original.checked_at))
        review=call('insurance.exception.review',dict(check=check,conclusion='MaintainBlock',reason='QA original risk retained',file=file['file']))
        expect('Exception review preserves original finding and never authorizes billing',not review['content']['billing_authorized'] and frappe.db.get_value('Rehab Insurance Check',check,'payload_digest')==original.payload_digest)
        recheck=call('insurance.exception.recheck',dict(check=check))
        expect('Recheck uses original policy with current facts',recheck['content']['policy']['name']==policy and not recheck['content']['billing_authorized'])
        frappe.set_user(officer)
        retirement=call('insurance.rule.retire',dict(name=rule['name'],expected=rule['modified'],reviewer=reviewer,reason='QA retirement',impact='QA isolated version only'))
        expect('Retirement request does not disable runtime',frappe.db.get_value('Rehab Insurance Policy',rule['content']['native_policy'],'status')=='Published')
        frappe.set_user(reviewer)
        retirement=call('insurance.retirement.review',dict(name=retirement['name'],expected=retirement['modified'],decision='approve',reason='QA independent retirement review',confirmed=True))
        expect('Retirement approval preserves original version',frappe.db.get_value('Rehab Insurance Policy',rule['content']['native_policy'],'status')=='Withdrawn')
        try:directory(binding,company,p['valid_from'])
        except frappe.ValidationError:proof.append('Retired replacement cannot fall back to old native policy')
        else:raise AssertionError('Retired replacement silently fell back')
        return dict(passed=len(proof),checks=proof,rolled_back=True)
    finally:
        frappe.db.rollback(save_point='billing_insurance_qa')
        frappe.set_user(actor)


def prepare_ui(company,officer,reviewer,policy,check):
    assert frappe.local.site=='test_rehab_v11_20261106'
    from rehab import billing_v11_api as api
    from rehab.billing_v11_policy import roles
    p=json.loads(frappe.get_doc('Rehab Insurance Policy',policy).content_json)
    def call(action,data):return api.command(action,str(uuid.uuid4()),data)
    frappe.set_user(officer)
    assert not roles()&{'Rehab Manager','Rehab Auditor','System Manager'}
    coding={k:p[k] for k in ('company','payor','jurisdiction','source_reference','valid_from','valid_to','catalog')}
    coding.update(title='【演示】V11医保项目编码独立复核',source_version='QA独立原始编码版本')
    existing=frappe.db.get_value('Rehab Billing Workspace',{'kind':'InsuranceCode','company':company,'title':coding['title'],'status':'Published'},'name')
    if existing:
        from rehab import billing_v11_store as S
        code=S.public(S.read(existing))
    else:
        code=call('insurance.code.save',dict(company=company,content=coding))
        code=call('insurance.code.submit',dict(name=code['name'],expected=code['modified'],reviewer=reviewer))
        frappe.set_user(reviewer)
        code=call('insurance.code.review',dict(name=code['name'],expected=code['modified'],decision='approve',reason='仅QA明确原生编码与适用范围',confirmed=True))
    frappe.set_user(officer)
    definition={k:p[k] for k in ('company','payor','jurisdiction','source_reference','valid_from','valid_to','review_due_on','rules')}
    scope=frappe.get_all('Rehab Insurance Scope',filters={'company':company,'status':'Published'},pluck='name',order_by='version desc',limit_page_length=1)[0]
    definition.update(title='【演示】V11医保规则专业发布审核',codes=[code['name']],scope_anchor=scope)
    rule=call('insurance.rule.save',dict(company=company,content=definition))
    trial=call('insurance.rule.trial',dict(name=rule['name'],expected=rule['modified'],checks=[check]))
    assert not any(r['changed'] or r['missing'] for r in trial['content']['rows'])
    rule=call('insurance.rule.submit',dict(name=rule['name'],expected=rule['modified'],reviewer=reviewer,trial=trial['name']))
    return dict(code=code['name'],rule=rule['name'],trial=trial['name'],check=check)
