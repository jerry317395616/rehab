"""V11 insurance authoring, independent review and immutable exception evidence."""
import json
import uuid
import frappe
from frappe.utils import now_datetime, today
from rehab import billing_v11_store as S
from rehab import billing_v11_insurance_rules as R
from rehab.patient_portal_rules import canonical, digest, text
from rehab.protocol_api import checked, version
from rehab.insurance_rules import POLICY
from rehab.insurance_current import current_sources
from rehab.screening_rules import screening_operation
from rehab.billing_v11_readcache import cached

KINDS = ['InsuranceCode', 'InsuranceRule', 'InsuranceTrial', 'InsuranceDisposition', 'InsuranceRetirement', 'ExceptionReview', 'ExceptionRecheck','InsuranceEvidence']
ACTIONS = {'insurance.code.save', 'insurance.code.submit', 'insurance.code.review', 'insurance.rule.save',
 'insurance.rule.trial', 'insurance.trial.disposition', 'insurance.disposition.review', 'insurance.rule.submit',
 'insurance.rule.review', 'insurance.rule.retire', 'insurance.retirement.review', 'insurance.exception.review', 'insurance.exception.recheck',
 'insurance.code.discard', 'insurance.rule.discard','insurance.exception.current_check'}


def require(capability, company):
    S.policy.require(capability, company)


def patient_label(name):
    return S.policy.native('Patient',name,{'patient_name'}).patient_name


def read_check(name,recompute=False):
    return cached('insurance_check_read',(name,recompute),lambda:_read_check(name,recompute))


def _read_check(name,recompute=False):
    from rehab.insurance_check_api import read
    from rehab.billing_v11_sources import insurance_sources
    company=frappe.db.get_value('Rehab Insurance Check',name,'company')
    if not company:frappe.throw('原医保校验不存在。')
    with insurance_sources(company):return read(name,recompute=recompute)


def native(dt, name):
    from rehab.insurance_sources import FIELDS
    from rehab.protocol_permissions import fields_allowed
    from rehab.insurance_current import source_visible, read_doc
    if dt not in FIELDS or not fields_allowed(dt, FIELDS[dt]) or not source_visible(dt, name):
        S.deny('当前医保岗位缺少原始目录或字段的读取权限。')
    d = read_doc(dt, name)
    return {k: str(d.get(k)) if d.get(k) is not None else None for k in sorted(FIELDS[dt])}


def activation(definition,active=True):
    """Explicit published institution scope; never silently create a global binding."""
    from rehab.insurance_case_rules import SCOPE
    from rehab.insurance_case_sources import current_scope,directory,get_scope
    name=checked(text,definition.get('scope_anchor'),'原生已审核医保适用范围')
    # Use the same selected-binding projection as native case resolution.
    # Do not load unrelated regions' entire policy graphs for each rule row.
    # The UI cache is request/actor-bound; writes still query current sources.
    scope,value=cached('insurance_scope_read',(name,definition['company']),lambda:get_scope(name,definition['company']))
    if digest(json.loads(scope.source_json))!=scope.source_digest:frappe.throw('机构适用范围的冻结来源摘要不一致。')
    if scope.company!=definition['company'] or digest(value)!=scope.content_digest:frappe.throw('所选医保适用范围与机构或原摘要不一致。')
    bindings=[b for b in value['bindings'] if (b['payor'],b['jurisdiction'])==(definition['payor'],definition['jurisdiction'])]
    if len(bindings)!=1:frappe.throw('所选适用范围未明确绑定本地区、支付方和原规则系列。')
    binding=bindings[0]
    from rehab.insurance_api import read as read_policy
    original=read_policy(POLICY,binding['policy_anchor'])
    if active:
        selected,_=current_scope(scope.company,definition['valid_from'])
        if scope.status!='Published' or selected.name!=scope.name or not value['valid_from']<=definition['valid_from']<=definition['valid_to']<=value['valid_to']:
            frappe.throw('本版规则期间须处于当前已审核原生适用范围内；请重新选择或先完成院方范围审核。')
        original=directory(binding,scope.company,definition['valid_from'])
    return dict(scope=scope.name,scope_digest=scope.content_digest,scope_source_digest=scope.source_digest,
        policy_anchor=binding['policy_anchor'],family=original.family,replaces=original.name,replaces_digest=original.content_digest,
        payor=binding['payor'],jurisdiction=binding['jurisdiction'],valid_from=definition['valid_from'],valid_to=definition['valid_to'])


def sources(value, active=False):
    cache = {}
    def read(dt, name):
        if (dt, name) not in cache: cache[dt, name] = native(dt, name)
        return cache[dt, name]
    read('Company', value['company']); payor = read('Insurance Payor', value['payor'])
    if active and payor['disabled'] == '1': frappe.throw('医保支付方已停用。')
    for row in value['catalog']:
        therapy = read('Therapy Type', row['therapy_type']); item = read('Item', row['item_code'])
        system = read('Code System', row['code_system']); coding = read('Code Value', row['code_value'])
        read('UOM', row['source_uom'])
        if active:
            if therapy['item'] != item['name'] or therapy['disabled'] == '1' or therapy['is_billable'] != '1' or item['disabled'] == '1' or item['is_sales_item'] != '1':
                frappe.throw('原生治疗、收费项目及其有效状态不一致。')
            if system['disabled'] == '1' or coding['code_system'] != system['name'] or not coding['code_value']:
                frappe.throw('原始医保编码不存在或不属于所选编码系统。')
            if payor['code_system'] and payor['code_system'] != system['name']:
                frappe.throw('医保编码系统与支付方不一致。')
    for rule in value.get('rules', []):
        if rule['kind'] == 'department':
            for name in rule['params']['departments']: read('Medical Department', name)
        if rule['kind'] == 'max_amount': read('Currency', rule['params']['currency'])
    result={dt: [v for (kind, _), v in sorted(cache.items()) if kind == dt] for dt in sorted({x[0] for x in cache})}
    if value.get('schema')=='rehab-insurance-policy-v2':
        # Match native policy source contracts, including the empty exclusion predicate.
        if value.get('excluded_items'):frappe.throw('此页面不允许将康复收费排除出医保核验。')
        result['excluded_therapy_predicate']=digest([])
    return result


def authorize_record(doc):
    """Called by store for reads and replay; deliberately does not call S.read."""
    if doc.kind not in KINDS: return
    value = S.value(doc)
    if value.get('rule'):
        original=frappe.get_doc(S.RECORD,value['rule'])
        S.policy.read_kind(original.kind,original.company,original.department or '')
        original_value=S.value(original)
        if original.kind!='InsuranceRule' or original.company!=doc.company or digest(original_value)!=original.content_digest:S.deny('医保处置与原规则范围或摘要不一致。')
        sources(original_value['policy'])
        if original_value.get('activation'):activation(original_value['definition'],False)
    if doc.kind in ('InsuranceCode', 'InsuranceRule'): sources(value.get('policy') or value['definition'])
    if doc.kind=='InsuranceRule' and value.get('activation'):activation(value['definition'],False)
    if doc.kind in ('ExceptionReview', 'ExceptionRecheck','InsuranceEvidence','InsuranceDisposition'):
        read_check(value['check'])
        if value.get('original_check'):read_check(value['original_check'])
    for name in value.get('checks', []):
        read_check(name)
    if value.get('file') and isinstance(value['file'],dict):
        from rehab.billing_v11_files import authorized_file
        authorized_file(value['file']['name'],skip_record=getattr(frappe.local,'billing_v11_chain',set()))


def company_lock(company):
    frappe.db.sql('select name from tabCompany where name=%s for update', (company,))


def allowed(doc, review=False):
    S.policy.require_global_scope('insurance_review' if review else 'insurance', doc.company)
    if review and (frappe.session.user == doc.author or doc.reviewer != frappe.session.user):
        S.deny('须由指定且不同于申请人的医保专业审核人员办理。')


def person(user, company):
    if not user or user == frappe.session.user or not S.policy.can('insurance_review',company,user=user):
        frappe.throw('请选择另一位有效的医保专业审核人员。')
    S.policy.require_global_scope('insurance_review',company,user=user)
    from rehab.assessment_api import _visible_link
    if not _visible_link('Company', company, user=user): frappe.throw('审核人员不在本机构授权范围。')
    return user


def finish(doc, message):
    return dict(S.public(doc), message=message), S.refs_for(doc), {}


def update_state(doc, status, action, reason=''):
    doc.status = status
    S.save(doc, action, reason)
    return doc


def queue(filters, page=1):
    company = filters.get('company') or ''
    require('read', company)
    tab = filters.get('tab', 'rules')
    if tab == 'exceptions':
        # Native Check.read is the authority; never project private raw rows.
        from rehab.insurance_check_api import project
        criteria={'company':company,'status':['in',['Risk','Blocked','Unknown']]}
        if filters.get('status'):
            if filters['status'] not in ('Risk','Blocked','Unknown'):frappe.throw('请选择有效的医保异常状态。')
            criteria['status']=filters['status']
        rows=[]; names=frappe.get_all('Rehab Insurance Check', filters=criteria, pluck='name', order_by='creation desc', limit_page_length=1001)
        if len(names)>1000: frappe.throw('请缩小机构范围后查询医保异常。')
        for name in names:
            try:
                d,v,current=read_check(name); p=project(d,v,current)
                rows.append(dict(name=d.name, title=v['policy_content']['title'], patient=d.patient,
                    patient_name=patient_label(d.patient), status=d.status,
                    modified=d.checked_at, policy=p['policy'], source_name=d.source_name, source_kind=d.source_kind))
            except frappe.PermissionError: continue
        q=(filters.get('search') or '').lower(); rows=[r for r in rows if not q or q in str(r).lower()]
        return dict(rows=rows[(page-1)*20:page*20], total=len(rows), page=page, has_more=page*20<len(rows))
    kinds={'rules':['InsuranceRule'],'codes':['InsuranceCode'],'trials':['InsuranceTrial','InsuranceDisposition'], 'history':['InsuranceRule','InsuranceRetirement']}.get(tab,['InsuranceRule'])
    return S.records(kinds, filters, page,exclude_statuses=('Cancelled',) if tab in ('rules','codes') else ())


def detail(name):
    if frappe.db.exists('Rehab Insurance Check', name):
        d,v,current=read_check(name,recompute=True); require('read',d.company)
        history=related_records(['ExceptionReview','ExceptionRecheck'],d.company,[('check',d.name),('original_check',d.name)])
        return dict(name=d.name,kind='Exception',company=d.company,patient=d.patient,
            patient_name=patient_label(d.patient),status=d.status,modified=str(d.checked_at),source_current=current,
            content=dict(check=d.name,policy=v['policy'],policy_content=v['policy_content'],result=v['result'],source_kind=d.source_kind,source_name=d.source_name,
                input_snapshot=v['facts']['current'],history_count=len(v['facts']['history']),original_digest=d.payload_digest),
            reviews=history,attachments=attachments(d.name,d.company,True))
    d=S.read(name); authorize_record(d)
    result=S.public(d); result['events']=S.history(d)
    if d.kind in ('ExceptionReview','ExceptionRecheck','InsuranceDisposition'):
        original,_,_=read_check(S.value(d)['check'])
        patient=S.policy.native('Patient',original.patient,{'patient_name'})
        result.update(patient=patient.name,patient_name=patient.patient_name)
    if d.kind=='InsuranceRule':
        result['related']=related_records(['InsuranceTrial','InsuranceDisposition','InsuranceRetirement'],d.company,[('rule',d.name)])
    result['can_edit']=d.kind in ('InsuranceCode','InsuranceRule') and d.author==frappe.session.user and d.status in ('Draft','Returned') and S.policy.can('insurance',d.company) and not frappe.db.exists('User Permission',{'user':frappe.session.user,'allow':'Medical Department'})
    result['can_review']=d.status=='PendingReview' and d.reviewer==frappe.session.user and d.author!=frappe.session.user and S.policy.can('insurance_review',d.company) and not frappe.db.exists('User Permission',{'user':frappe.session.user,'allow':'Medical Department'})
    result['versions']=[S.public(S.read(row.name)) for row in frappe.get_all(S.RECORD,filters={'root_record':d.root_record},fields=['name'],order_by='revision desc',limit_page_length=101)]
    if len(result['versions'])>100:frappe.throw('本业务版本超出完整在线范围，请按原编号申请审计。')
    result['attachments']=attachments(d.name,d.company)
    return result


def related_records(kinds,company,refs):
    """Narrow immutable references before full, per-record source authorization."""
    if not refs or any(field not in ('rule','trial','check','original_check') for field,_ in refs):raise ValueError('Invalid insurance reference')
    predicates=' or '.join('JSON_UNQUOTE(JSON_EXTRACT(content_json,%s))=%s' for _ in refs)
    values=[company,tuple(kinds)]
    for field,name in refs:values.extend(['$.'+field,name])
    names=frappe.db.sql('select name from `tabRehab Billing Workspace` where company=%s and kind in %s and ('+predicates+') order by modified desc,name limit 1001',tuple(values),pluck=True)
    if len(names)>1000:frappe.throw('关联业务超出完整在线范围，请按原编号审计。')
    rows=[]
    for name in names:
        doc=S.V.quietly(lambda:S.read(name))
        if doc:rows.append(S.public(doc))
    return rows


def attachments(name,company,check=False):
    criteria={'company':company,'kind':['in',['Evidence','InsuranceEvidence']]}
    if check:criteria['content_json']=['like','%'+name+'%']
    else:criteria['source_name']=name
    names=frappe.get_all(S.RECORD,filters=criteria,pluck='name',limit_page_length=1001)
    if len(names)>1000:frappe.throw('原业务附件超出完整在线范围，请按原编号审计。')
    from rehab.billing_v11_files import location
    rows=[]
    for reference in names:
        doc=S.V.quietly(lambda:S.read(reference))
        if not doc:continue
        value=S.value(doc)
        if value.get('record')!=name or not value.get('file'):continue
        rows.append(dict(name=doc.name,file=value['file'],file_name=value['file_name'],sha256=value['sha256'],url=location(value['file']),
            author_name=frappe.db.get_value('User',doc.author,'full_name') or '姓名未登记',creation=str(doc.creation)))
    return rows


def preview(action, data):
    company=data.get('company',''); require('read', company)
    if action=='insurance.sources':
        dt=data.get('doctype'); search=data.get('search','')
        from rehab.insurance_sources import FIELDS
        if dt not in FIELDS: frappe.throw('不支持该来源。')
        filters={'name':['like','%'+str(search)[:100]+'%']} if search else {}
        if dt=='Code Value' and data.get('code_system'): filters['code_system']=data['code_system']
        if dt=='Item' and data.get('therapy_type'):filters['name']=native('Therapy Type',data['therapy_type'])['item']
        rows=frappe.get_list(dt,filters=filters,pluck='name',limit_page_length=50)
        if data.get('selected') and data['selected'] not in rows and not (dt=='Item' and data.get('therapy_type') and data['selected']!=filters['name']):
            selected=frappe.get_list(dt,filters={**filters,'name':data['selected']},pluck='name',limit_page_length=1)
            rows.extend(selected)
        return dict(rows=[dict(value=n,label=(native(dt,n).get('display') or n)) for n in rows])
    if action=='insurance.options':
        from rehab.insurance_case_rules import SCOPE
        from rehab.insurance_case_api import read
        scopes=[]
        for name in frappe.get_all(SCOPE,filters={'company':company,'status':'Published'},pluck='name',limit_page_length=101):
            try:
                d=read(SCOPE,name);v=json.loads(d.content_json)
                scopes.append(dict(value=d.name,label=f'{d.title} · V{d.version} · {d.valid_from} 至 {d.valid_to}',bindings=v['bindings']))
            except frappe.PermissionError:continue
        return dict(codes=S.records(['InsuranceCode'],{'company':company,'status':'Published'},1,1000)['rows'],
            scopes=scopes,can_edit=S.policy.can('insurance',company) and not frappe.db.exists('User Permission',{'user':frappe.session.user,'allow':'Medical Department'}),
            can_review=S.policy.can('insurance_review',company),can_review_config=S.policy.can('insurance_review',company) and not frappe.db.exists('User Permission',{'user':frappe.session.user,'allow':'Medical Department'}))
    if action=='insurance.checks':
        from rehab.protocol_permissions import fields_allowed
        if not fields_allowed('Patient',{'name','patient_name'}):S.deny('缺少患者姓名字段的读取权限。')
        rows=[]
        query={};search=data.get('search') or ''
        if search:
            term=checked(text,search,'样本检索词',100);pattern='%'+term+'%'
            patients=frappe.get_list('Patient',or_filters={'name':['like',pattern],'patient_name':['like',pattern]},pluck='name',limit_page_length=1001)
            if len(patients)>1000:frappe.throw('患者匹配范围过大，请补充姓名或校验编号。')
            query['or_filters']=[['name','like',pattern]]+([['patient','in',patients]] if patients else [])
        for name in frappe.get_all('Rehab Insurance Check',filters={'company':company},pluck='name',order_by='creation desc,name',limit_page_length=21,**query):
            try:
                d,v,_=read_check(name); rows.append(dict(value=d.name,label=f'{patient_label(d.patient)} · {d.name} · {d.status}'))
            except frappe.PermissionError:continue
        return dict(rows=rows[:20],has_more=len(rows)>20)
    frappe.throw('医保预览操作无效。')


def native_create(value, request, previous=None):
    source=sources(value, True); family=uuid.uuid4().hex; number=1
    if previous:
        old=frappe.get_doc(POLICY, previous)
        if (old.company,old.payor,old.jurisdiction)!=(value['company'],value['payor'],value['jurisdiction']): frappe.throw('后继规则不可更换适用范围。')
        family=old.family
        number=int(frappe.db.sql(f'select coalesce(max(version),0) from `tab{POLICY}` where family=%s',(family,))[0][0])+1
    with screening_operation('insurance-config'):
        d=frappe.get_doc(dict(doctype=POLICY,company=value['company'],payor=value['payor'],jurisdiction=value['jurisdiction'],title=value['title'],
            valid_from=value['valid_from'],valid_to=value['valid_to'],review_due_on=value['review_due_on'],family=family,version=number,version_key=digest([family,number]),
            status='Draft',created_by=frappe.session.user,last_edited_by=frappe.session.user,content_json=canonical(value),content_digest=digest(value),
            source_json=canonical(source),source_digest=digest(source),request_key='v11-'+request,request_digest=digest(value))).insert(ignore_permissions=True)
    return d


def trial_approvals(rule, trial):
    rows=related_records(['InsuranceDisposition'],rule.company,[('trial',trial.name)])
    return [r['content']['check'] for r in rows if r['status']=='Published' and r['content']['trial']==trial.name and r['content']['rule']==rule.name]


def trial_sample(policy,name):
    """New encounter conditions need native lineage, never browser-supplied facts.

    Keep legacy trials byte-compatible. Store only source/fact digests with new
    comparisons; original patient identities stay behind native read authority.
    """
    from rehab.insurance_encounter_sources import required,assemble_facts
    needs_context=required(policy)
    original,baseline,is_current=read_check(name,recompute=needs_context)
    if not needs_context:return original,baseline,baseline['facts'],{}
    if not is_current:frappe.throw('按次就诊试算须使用与当前来源一致的封存样本，请先重新采集并核验。')
    from rehab.insurance_history_sources import collect
    from rehab.billing_v11_sources import insurance_sources
    actors={e['occurrence']:e['actors'] for e in baseline['facts']['current']}
    with insurance_sources(original.company),current_sources() as proof:
        collected=collect(original.source_kind,original.source_name)
        built=checked(assemble_facts,policy,collected,actors)
        facts=built['facts']
        source_digest=digest(json.loads(json.dumps(dict(history=collected['evidence'],encounters=built['encounter_evidence']),default=str)))
    fact_digest=digest({k:v for k,v in facts.items() if k!='clock'}|dict(day=facts['clock'][:10]))
    return original,baseline,facts,dict(encounter_source_digest=source_digest,encounter_facts_digest=fact_digest)


def trial_sources_current(policy,trial):
    for row in trial['rows']:
        if 'encounter_source_digest' not in row:continue
        original,_,_,proof=trial_sample(policy,row['check'])
        if original.payload_digest!=row['input_digest'] or any(row.get(k)!=v for k,v in proof.items()):frappe.throw('单次就诊试算的原始就诊或历史来源已变化，请重新试算并核对差异。')


def command(action, data, request):
    if data.get('company'):
        for ref in ('name','check'):
            if not data.get(ref):continue
            if frappe.db.exists(S.RECORD,data[ref]):target=S.read(data[ref])
            else:target=read_check(data[ref])[0]
            if target.company!=data['company']:frappe.throw('当前机构与所选医保业务不一致，请切换机构后重新核对。')
    if action in ('insurance.code.save','insurance.rule.save'):
        company=data.get('company');S.policy.require_global_scope('insurance',company);company_lock(company)
        previous=S.read(data['previous'],True) if data.get('previous') else None
        doc=S.read(data['name'],True) if data.get('name') else None
        kind='InsuranceCode' if '.code.' in action else 'InsuranceRule'
        if doc:
            allowed(doc);version(doc,data.get('expected'));
            if doc.kind!=kind or doc.company!=company or doc.author!=frappe.session.user or doc.status not in ('Draft','Returned'):S.deny('只可编辑同机构本人未提交草稿。')
        if previous and (previous.kind!=kind or previous.company!=company): frappe.throw('后继版本的种类和机构不可更换。')
        if kind=='InsuranceCode':
            definition=checked(R.code,dict(data['content'],company=company));value=dict(definition=definition,sources=sources(definition,True));title=definition['title']
        else:
            code_docs=[S.read(n,kind='InsuranceCode') for n in data['content'].get('codes',[])]
            if any(d.status!='Published' for d in code_docs):frappe.throw('规则只能引用已专业复核的编码。')
            definition=dict(data['content'],company=company);p=checked(R.policy,definition,[S.value(d)['definition'] for d in code_docs]);title=p['title']
            binding=activation(definition)
            prior_native=S.value(previous).get('native_policy') if previous else None
            if prior_native and frappe.db.get_value(POLICY,prior_native,'family')!=binding['family']:frappe.throw('后继版本不能改换原生医保适用系列。')
            if doc and frappe.db.get_value(POLICY,S.value(doc)['native_policy'],'status')=='Draft':
                nd=frappe.get_doc(POLICY,S.value(doc)['native_policy'])
                if nd.status!='Draft':frappe.throw('原生规则已提交，请新建下一版本。')
                if nd.family!=binding['family']:frappe.throw('此草稿已绑定另一原生规则系列，不能改挂范围。')
                nd.update(dict(title=p['title'],valid_from=p['valid_from'],valid_to=p['valid_to'],review_due_on=p['review_due_on'],content_json=canonical(p),content_digest=digest(p),source_json=canonical(sources(p,True)),source_digest=digest(sources(p,True)),last_edited_by=frappe.session.user))
                with screening_operation('insurance-config'):nd.save(ignore_permissions=True)
            else:nd=native_create(p,request,S.value(doc)['native_policy'] if doc else prior_native or binding['replaces'])
            value=dict(definition=definition,policy=p,native_policy=nd.name,codes=[d.name for d in code_docs],sources=sources(p,True),activation=binding)
        if doc:
            doc.title=title;S.edit(doc,data['expected'],value);doc=S.read(doc.name)
        else:doc=S.create(kind,title,value,company=company,previous=previous.name if previous else None)
        return finish(doc,'医保草稿已保存。')
    if action=='insurance.exception.current_check':
        from rehab import insurance_history_api as history,insurance_check_api as checks
        from rehab.billing_v11_sources import insurance_sources
        from rehab.billing_v11_readcache import request as source_read_request
        original,_,_=read_check(data['check']);require('insurance_review',original.company)
        # Only the non-mutating source graph is reused. These APIs append new
        # immutable captures/checks, never modify governing source records.
        with insurance_sources(original.company),source_read_request():
            captured=history.capture(original.source_kind,original.source_name,str(uuid.uuid5(uuid.NAMESPACE_URL,request+':history')),True)
            updated=checks.run(captured['document']['name'],str(uuid.uuid5(uuid.NAMESPACE_URL,request+':check')),True)
            checked_doc,current,_=read_check(updated['document']['name'])
        require('insurance_review',original.company)
        doc=S.create('ExceptionRecheck','按当前适用规则重新核验',dict(check=checked_doc.name,original_check=original.name,mode='CurrentPolicy',
            policy=current['policy'],facts=current['facts'],result=current['result'],source_kind=checked_doc.source_kind,source_name=checked_doc.source_name,
            original_digest=original.payload_digest,billing_authorized=False),company=original.company,status='Completed')
        return finish(doc,'已重新采集完整原生来源并按当前适用规则保存新结论；未改变治疗或费用。')
    if action=='insurance.exception.review':
        d,v,_=read_check(data['check']);require('insurance_review',d.company)
        conclusion=data.get('conclusion')
        if conclusion not in ('CorrectData','MaintainBlock','PolicyException'):frappe.throw('请选择明确的复核处置。')
        reason=checked(text,data.get('reason'),'实际复核依据',2000)
        # A request to use an exception cannot itself downgrade a blocking finding.
        authority=None
        if conclusion=='PolicyException':
            authority=S.read(data.get('approved_plan'),kind='InsuranceDisposition')
            if authority.status!='Published' or authority.company!=d.company or S.value(authority)['check']!=d.name:frappe.throw('例外处置必须引用针对本次校验、已独立审核的院方处理方案。')
        file=attachment(data.get('file'),d.company,d.name)
        doc=S.create('ExceptionReview','医保异常人工复核',dict(check=d.name,conclusion=conclusion,reason=reason,file=file,approved_plan=authority.name if authority else None,original_digest=d.payload_digest,billing_authorized=False),company=d.company,status='Completed')
        return finish(doc,'复核意见已留存，原医保阻断和治疗事实保持原样。')
    if action=='insurance.exception.recheck':
        from rehab.insurance_check_sources import current_services,qualification
        from rehab.insurance_history_sources import collect
        from rehab.insurance_encounter_sources import assemble_facts
        from rehab.billing_v11_sources import insurance_sources
        d,v,_=read_check(data['check']);require('insurance_review',d.company)
        with insurance_sources(d.company),current_sources() as proof:
            if digest(sources(v['policy_content'],True))!=v['policy']['source_digest']:frappe.throw('原规则编码来源已改变，请先核对原始依据，不能推定通过。')
            collected=collect(d.source_kind,d.source_name);actors={};actor_evidence=[]
            roles=sorted({role for r in v['policy_content']['rules'] if r.get('enabled',True) and r['kind']=='qualification' and v['stage'] in r['stages'] for role in r['params']['roles']})
            for service in current_services(collected):
                occurrence=('task:' if d.source_kind=='task' else 'session:')+service['source_name']
                actors[occurrence]={role:qualification(d.company,service,role,actor_evidence) for role in roles}
            built=checked(assemble_facts,v['policy_content'],collected,actors)
            current=dict(value=dict(facts=built['facts']),evidence=json.loads(json.dumps(dict(history=collected['evidence'],sources=proof,actors=actor_evidence),default=str)))
        # Always use the original policy with newly sourced facts.
        result=checked(R.comparison,v['policy_content'],v['policy_content'],current['value']['facts'])['after']
        doc=S.create('ExceptionRecheck','医保原规则重新校验',dict(check=d.name,policy=v['policy'],facts=current['value']['facts'],result=result,
            source_kind=d.source_kind,source_name=d.source_name,patient=d.patient,evidence=current['evidence'],original_digest=d.payload_digest,billing_authorized=False),company=d.company,status='Completed')
        return finish(doc,'已按原规则生成新的校验结论；收费仍须重新核对。')
    doc=S.read(data['name'],True);version(doc,data.get('expected'));company_lock(doc.company)
    if action.endswith('.review'):allowed(doc,True)
    else:allowed(doc)
    value=S.value(doc)
    if action in ('insurance.code.discard','insurance.rule.discard'):
        expected_kind='InsuranceCode' if '.code.' in action else 'InsuranceRule'
        if doc.kind!=expected_kind or doc.status not in ('Draft','Returned') or doc.author!=frappe.session.user:S.deny('只能作废本人未发布的编码或规则草稿。')
        reason=checked(text,data.get('reason'),'作废依据',2000)
        # The backing native policy is an unpublished draft/rejection retained
        # as evidence. It never enters current reviewed version selection.
        if doc.kind=='InsuranceRule' and frappe.db.get_value(POLICY,value['native_policy'],'status') not in ('Draft','Rejected'):frappe.throw('原生规则已提交或发布，不能作废此草稿。')
        update_state(doc,'Cancelled','DraftDiscarded',reason)
        return finish(doc,'草稿已作废，原始内容、未发布的原生草稿及操作历史全部保留。')
    if action=='insurance.rule.trial':
        if doc.kind!='InsuranceRule' or doc.status not in ('Draft','Returned'):frappe.throw('仅可试算未发布规则草稿。')
        checks=data.get('checks',[])
        if not isinstance(checks,list) or not 1<=len(checks)<=100 or len(checks)!=len(set(checks)):frappe.throw('请选择1至100个不同的已封存真实样本。')
        rows=[]
        for name in checks:
            original,baseline,facts,proof=trial_sample(value['policy'],name)
            if original.company!=doc.company:frappe.throw('试算样本不在本机构。')
            rows.append(dict(check=name,input_digest=original.payload_digest,**proof,**checked(R.comparison,value['policy'],baseline['policy_content'],facts)))
        result=S.create('InsuranceTrial','规则升级试算',dict(rule=doc.name,rule_digest=doc.content_digest,checks=checks,rows=rows),company=doc.company,status='Completed')
        return finish(result,'试算已保存；未修改执行、历史校验或费用。')
    if action=='insurance.trial.disposition':
        if doc.kind!='InsuranceTrial':frappe.throw('请选择实际试算批次。')
        if data.get('check') not in {r['check'] for r in value['rows'] if r['changed']}:frappe.throw('请选择本批存在差异的样本。')
        result=S.create('InsuranceDisposition','试算差异处理方案',dict(rule=value['rule'],trial=doc.name,check=data['check'],reason=checked(text,data.get('reason'),'差异原因',2000),plan=checked(text,data.get('plan'),'处理方案',4000),file=attachment(data.get('file'),doc.company,doc.name)),company=doc.company,status='PendingReview',reviewer=person(data.get('reviewer'),doc.company))
        return finish(result,'处理方案已提交独立专业审核。')
    if action in ('insurance.code.submit','insurance.rule.submit'):
        if doc.status not in ('Draft','Returned') or doc.author!=frappe.session.user:frappe.throw('仅本人草稿可提交。')
        reviewer=person(data.get('reviewer'),doc.company)
        if action=='insurance.rule.submit':
            if doc.kind!='InsuranceRule':frappe.throw('请选择规则草稿。')
            if activation(value['definition'])!=value.get('activation'):frappe.throw('原生适用范围或待替换规则已变化，请重新保存并试算。')
            trial=S.read(data.get('trial'),kind='InsuranceTrial')
            if S.value(trial)['rule']!=doc.name:frappe.throw('试算批次不属于本规则。')
            checked(R.trial_ready,S.value(trial),doc.content_digest,trial_approvals(doc,trial))
            trial_sources_current(value['policy'],S.value(trial))
            # Keep the trial reference outside frozen policy content; event binds it.
            nd=frappe.get_doc(POLICY,value['native_policy'])
            if nd.status!='Draft':frappe.throw('原规则状态已变化，请重新核对。')
            nd.update(dict(status='Pending Review',reviewer=reviewer,submitted_at=now_datetime()))
            with screening_operation('insurance-config'):nd.save(ignore_permissions=True)
        elif doc.kind!='InsuranceCode':frappe.throw('请选择编码映射。')
        doc.reviewer=reviewer;update_state(doc,'PendingReview','Submitted',data.get('trial',''))
        return finish(doc,'已提交独立医保专业审核。')
    if action in ('insurance.rule.retire',):
        if doc.kind!='InsuranceRule' or doc.status!='Published':frappe.throw('仅已发布规则可申请停止后续使用。')
        result=S.create('InsuranceRetirement','医保规则停用申请',dict(rule=doc.name,reason=checked(text,data.get('reason'),'停用依据',2000),impact=checked(text,data.get('impact'),'业务影响及替代安排',4000)),company=doc.company,status='PendingReview',reviewer=person(data.get('reviewer'),doc.company))
        return finish(result,'停用申请已送专业审核，当前规则继续有效。')
    if action.endswith('.review'):
        expected_kind={'insurance.code.review':'InsuranceCode','insurance.rule.review':'InsuranceRule','insurance.disposition.review':'InsuranceDisposition','insurance.retirement.review':'InsuranceRetirement'}[action]
        if doc.kind!=expected_kind or doc.status!='PendingReview':frappe.throw('当前对象不在待审核状态。')
        decision=data.get('decision');reason=checked(text,data.get('reason'),'本次实际审核意见',2000)
        if decision not in ('approve','return') or data.get('confirmed') is not True:frappe.throw('请选择互斥审核结论并确认原始证据。')
        if decision=='approve':
            if doc.kind in ('InsuranceCode','InsuranceRule'):
                if digest(sources(value.get('policy') or value['definition'],True))!=digest(value['sources']):frappe.throw('原始目录或项目已变化，请退回重新核对。')
                if doc.kind=='InsuranceCode':
                    others=frappe.get_all(S.RECORD,filters={'kind':'InsuranceCode','company':doc.company,'status':'Published'},fields=['root_record','content_json','content_digest'],limit_page_length=5001)
                    if len(others)>5000:frappe.throw('完整编码冲突范围超出在线核对上限，请缩小院方配置范围。')
                    for other in others:
                        body=json.loads(other.content_json)
                        if digest(body)!=other.content_digest:frappe.throw('已发布编码原始摘要不一致，不能判断无冲突。')
                        o=body['definition'];a=value['definition']
                        if other.root_record==doc.root_record:continue
                        if (o['payor'],o['jurisdiction'])==(a['payor'],a['jurisdiction']) and max(o['valid_from'],a['valid_from'])<=min(o['valid_to'],a['valid_to']) and {x['therapy_type'] for x in o['catalog']}&{x['therapy_type'] for x in a['catalog']}:frappe.throw('同一范围和期间已有冲突医保编码。')
            if doc.kind=='InsuranceRule':publish_native(doc,reason)
            if doc.kind=='InsuranceRetirement':
                original=S.read(value['rule'],True,kind='InsuranceRule');nd=frappe.get_doc(POLICY,S.value(original)['native_policy'])
                if original.status!='Published' or nd.status!='Published':frappe.throw('规则状态已变化。')
                nd.status='Withdrawn';nd.withdraw_reason=reason
                with screening_operation('insurance-config'):nd.save(ignore_permissions=True)
                update_state(original,'Suspended','Suspended',reason)
        else:
            if doc.kind=='InsuranceRule':
                nd=frappe.get_doc(POLICY,value['native_policy']);nd.update(dict(status='Rejected',reviewed_by=frappe.session.user,reviewed_at=now_datetime(),review_note=reason))
                with screening_operation('insurance-config'):nd.save(ignore_permissions=True)
        update_state(doc,'Published' if decision=='approve' else 'Returned','Approved' if decision=='approve' else 'Returned',reason)
        return finish(doc,'审核结果及原始证据已保存。')
    frappe.throw('医保操作无效。')


def attachment(name,company,record):
    name=checked(text,name,'私有证据附件')
    from rehab.billing_v11_files import authorized_file,location
    d=authorized_file(name)
    evidence=frappe.get_doc(S.RECORD,d.attached_to_name)
    if evidence.company!=company or S.value(evidence)['record']!=record:S.deny('证据不属于本机构本次原业务。')
    return dict(name=d.name,file_name=d.file_name,url=location(d.name))


def publish_native(doc,reason):
    value=S.value(doc);p=value['policy'];nd=frappe.get_doc(POLICY,value['native_policy'])
    if activation(value['definition'])!=value.get('activation') or nd.family!=value['activation']['family']:frappe.throw('本次待替换原生规则或适用范围已变化，须退回重新核对。')
    if nd.status!='Pending Review' or nd.reviewer!=frappe.session.user or nd.content_digest!=digest(p):frappe.throw('原生待审核规则版本不一致。')
    if p['review_due_on']<today():frappe.throw('规则已超过院方复核期限。')
    submitted=[e for e in S.history(doc) if e['action']=='Submitted']
    if not submitted:frappe.throw('缺少本次提交时的试算依据。')
    trial=S.read(submitted[-1]['note'],kind='InsuranceTrial')
    if S.value(trial)['rule']!=doc.name:frappe.throw('本次试算与原规则不一致。')
    checked(R.trial_ready,S.value(trial),doc.content_digest,trial_approvals(doc,trial))
    trial_sources_current(p,S.value(trial))
    others=frappe.get_all(POLICY,filters={'family':nd.family,'status':['in',['Published','Withdrawn']]},fields=['name','version','valid_from'])
    if any(int(o.version)>=int(nd.version) or str(o.valid_from)>p['valid_from'] for o in others):frappe.throw('已有更新规则或生效时间冲突。')
    nd.update(dict(status='Published',reviewed_by=frappe.session.user,reviewed_at=now_datetime(),review_note=reason))
    with screening_operation('insurance-config'):nd.save(ignore_permissions=True)
