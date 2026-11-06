"""Source-authorized quality runs, immutable findings and independent exclusions."""
import json
from datetime import timedelta
import frappe
from frappe.utils import get_datetime, getdate, now_datetime, nowdate
from rehab import document_v10_store as S
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.patient_portal_rules import canonical
from rehab.protocol_api import version, checked
from rehab.quality_permissions import reader, writer, scope
from rehab.knowledge_permissions import reviewer as professional
from rehab.document_v10_qc_rules import text, confirm, independent, ratio

ACTIONS = {'qc_run','qc_retry','qc_generate_issues','qc_exclusion_save','qc_exclusion_submit','qc_exclusion_review'}
RULE_SOURCES = {'assessment_timeliness':'Rehab Assessment Task','order_execution':'Rehab Treatment Task',
    'tcm_node':'Rehab Clinical Record','document_completeness':'Rehab Document Workspace','risk_verification':'Rehab Treatment Task'}

def access(write=False, company='', department=''):
    S.access()
    if not (writer() if write else reader()): S.deny('需要当前质控岗位授权。')
    if company and not scope(company,department): S.deny('没有本次机构或科室的质控授权。')

def value(doc): return json.loads(doc.content_json)

def put(doc, content, action, note=''):
    doc.content_json=canonical(content);doc.content_digest=digest(content)
    return S.save(doc,action,note)

def source(ref, patient='', encounter=''):
    from rehab.document_v10_sources import read_source
    return read_source(ref['doctype'],ref['name'],patient=patient,encounter=encounter)

def safe_source(ref):
    messages=list(getattr(frappe.local,'message_log',[]) or [])
    try: return source(ref), None
    except (frappe.PermissionError,frappe.ValidationError,frappe.DoesNotExistError):
        return None, '原始来源不可用、未获授权或关联不完整；本项未检查。'
    finally: frappe.local.message_log=messages

def ref_of(item): return {k:item[k] for k in ('doctype','name','digest','modified') if item.get(k)}

def window(data):
    start=str(getdate(data.get('starts_on') or nowdate()));end=str(getdate(data.get('ends_on') or start))
    if end<start or (getdate(end)-getdate(start)).days>365: frappe.throw('检查区间须为不超过366天的有效日期。')
    return start,end

def current_rule(doc):
    v=value(doc)
    if doc.kind!='QCRule': frappe.throw('请选择质控规则版本。')
    if doc.status=='Scheduled' and doc.effective_at and get_datetime(doc.effective_at)<=now_datetime():
        # Activation is explicit, locked and preserves the previous rule version.
        doc=S.read(doc.name,True,kind='QCRule')
        if doc.status=='Scheduled':
            frappe.db.sql('select name from `tabRehab Document Workspace` where name=%s for update',(doc.root_record,))
            active=frappe.get_all(S.RECORD,filters={'root_record':doc.root_record,'status':'Effective'},fields=['name','revision'],limit_page_length=100)
            if any(int(row.revision)>int(doc.revision) for row in active):
                doc.status='Superseded';S.save(doc,'Older Scheduled Rule Superseded');frappe.throw('该待生效版本已被更新审核版本替代。')
            doc.status='Effective';S.save(doc,'Rule Activated')
            for row in active:
                prior=S.read(row.name,True)
                if prior.name!=doc.name:prior.status='Superseded';S.save(prior,'Rule Superseded')
    if doc.status!='Effective': frappe.throw('正式检查只能采用已生效的独立审核版本。')
    return v

def candidates(rule, data):
    start,end=window(data);dt=RULE_SOURCES[rule['rule_type']]
    fs={'company':data['company']}
    if data.get('patient'):fs['patient']=data['patient']
    if dt==S.RECORD: fs['kind']=['in',['Document','DocumentIndex','Communication','Consent']]
    datefield='due_date' if dt=='Rehab Assessment Task' and rule['time_basis']=='due_date' else 'starts_at' if dt=='Rehab Treatment Task' and rule['time_basis']=='actual' else 'actual_start' if dt=='Rehab Clinical Record' and rule['time_basis']=='actual' else 'creation'
    fs[datefield]=['between',[start,end] if datefield=='due_date' else [start+' 00:00:00',end+' 23:59:59.999999']]
    if data.get('department') and frappe.get_meta(dt).has_field('department'):fs['department']=data['department']
    # Freeze candidate identifiers only; content is projected by the source API under this user.
    rows=frappe.get_list(dt,filters=fs,fields=['name','modified'],order_by='name',limit_page_length=2001) if dt!=S.RECORD else frappe.get_all(dt,filters=fs,fields=['name','modified'],order_by='name',limit_page_length=2001)
    if len(rows)>2000:frappe.throw('检查范围超过2000条，请按科室或时期拆分。')
    return [dict(doctype=dt,name=r.name,expected_modified=str(r.modified)) for r in rows]

def evaluate(rule, ref, as_of):
    s,gap=safe_source(ref)
    if gap:return dict(source_ref=ref,included=False,numerator=False,unavailable=True,reason=gap)
    if ref.get('expected_modified') and s['modified']!=ref['expected_modified']:
        return dict(source_ref=ref,included=False,numerator=False,unavailable=True,reason='来源在批次输入冻结后变化，原范围保留且本项未检查，请另建新批次。')
    if s.get('status') in ('Cancelled','Voided','Withdrawn'):
        return dict(source_ref=ref_of(s),included=False,numerator=False,reason='已取消或作废来源，按固定口径排除。')
    dt=ref['doctype'];doc=frappe.get_doc(dt,ref['name'])
    kind=rule['rule_type'];facts={};hit=False;reason=''
    if kind=='assessment_timeliness':
        due=doc.get('due_date')
        if not due:return dict(source_ref=ref_of(s),included=False,numerator=False,unavailable=True,reason='原评估缺少应完成时间，不能推断时效。')
        deadline=get_datetime(str(due)+' 23:59:59')+timedelta(hours=rule.get('threshold_hours',0))
        completed=doc.get('submitted_at');late=bool(completed and get_datetime(completed)>deadline)
        hit=late or (get_datetime(as_of)>deadline and doc.status!='Completed')
        facts=dict(due_at=str(deadline),completed_at=str(completed) if completed else None,status=doc.status)
        reason='原评估超过应完成时间；后续补齐仍保留原时效事实。' if hit else '本次快照未命中评估时效条件。'
    elif kind=='order_execution':
        from rehab import treatment_v9_records as records
        order,key,run,actual,_=records.facts(doc)
        executed=bool(actual and actual.get('status') in ('Ended','Completed','Submitted'))
        authorized=order.status=='Authorized' and bool(order.signature_verified)
        hit=executed and not authorized
        facts=dict(order=order.name,order_status=order.status,signature_verified=bool(order.signature_verified),execution_status=actual.get('status') if actual else 'Not Started',classification='实际执行不一致' if hit else '已阻断' if not authorized else '未命中',fee_state='独立核对')
        reason='发生实际执行但医嘱确认或验签依据不完整。' if hit else '未发现实际违规执行；已阻断风险不记作违规完成。'
    elif kind=='risk_verification':
        from rehab.execution_api import by_task
        run=by_task(doc)
        from rehab.treatment_workstation_api import get_task
        state=get_task(doc.name)
        risk=state.get('preflight') or state.get('checks') or {}
        # Only explicit verification evidence can establish compliance.
        verified=bool(run and run.get('risk_check') and run.get('context_digest'))
        started=bool(run and run.get('actual_start'))
        hit=started and not verified
        facts=dict(execution=run.name if run else None,started=started,verification_digest=run.get('context_digest') if run else None)
        reason='实际开始前没有可核对的风险核验摘要。' if hit else '尚未实际开始或已有执行时冻结的核验摘要。'
    elif kind=='tcm_node':
        hit=doc.status=='Submitted' and not str(doc.get('outcome') or '').strip()
        facts=dict(status=doc.status,outcome_present=bool(doc.get('outcome')))
        reason='中医记录已提交但缺少疗效结论节点。' if hit else '本次未发现已提交记录的疗效结论缺项。'
    else:
        v=value(S.read(doc.name));body=v.get('body') or v.get('sections')
        signature=v.get('signature_state') or v.get('signing_status') or '待独立核对'
        archive=v.get('archive_state') or v.get('archive_status') or '待独立核对'
        hit=not bool(body) or doc.status in ('Draft','Pending Signature','Archive Failed')
        facts=dict(body_present=bool(body),document_status=doc.status,signature_status=signature,archive_status=archive)
        reason='正文缺失、草稿、待签或归档异常，具体状态分别核对。' if hit else '本次文书快照未命中规则。'
    return dict(source_ref=ref_of(s),patient=s.get('patient'),company=s.get('company'),encounter_key=s.get('encounter_key'),patient_episode=s.get('patient_episode'),title=s.get('title') or ref['name'],source_url=s.get('source_url'),included=True,numerator=not hit,hit=hit,reason=reason,facts=facts)

def calculate(rule, data, frozen=None, as_of=None):
    as_of=as_of or str(now_datetime());refs=frozen if frozen is not None else candidates(rule,data)
    rows=[evaluate(rule,r,as_of) for r in refs]
    return dict(rows=rows,as_of=as_of,source_refs=[r['source_ref'] for r in rows if not r.get('unavailable')],gaps=[r for r in rows if r.get('unavailable')],**ratio(rows))

def queue(filters,page=1):
    access(company=filters.get('company',''),department=filters.get('department',''))
    kind=filters.get('kind') or 'QCHit'
    if kind not in ('QCCheck','QCHit','QCExclusion'):frappe.throw('质控清单类别无效。')
    result=S.records([kind],filters,1,limit=2000)
    rows=result['rows']
    if filters.get('rule_type'):rows=[r for r in rows if r['content'].get('rule_type')==filters['rule_type']]
    result=dict(rows=rows[(page-1)*20:page*20],total=len(rows),page=page,has_more=len(rows)>page*20)
    result['capabilities']=dict(can_run=writer(),can_generate=writer())
    return result

def detail(name):
    access();doc=S.read(name);v=value(doc)
    if doc.kind not in ('QCCheck','QCHit','QCExclusion'):frappe.throw('不是质控检查记录。')
    result=dict(record=S.public(doc),content=v,history=S.history(doc),capabilities=dict(can_run=writer(),can_generate=writer() and doc.kind=='QCCheck' and doc.status in ('Succeeded','Partial'),can_retry=writer() and doc.kind=='QCCheck' and doc.status=='Failed',can_exclude=writer() and doc.kind=='QCHit' and doc.status!='Excluded',can_submit=doc.kind=='QCExclusion' and doc.author==frappe.session.user and doc.status in ('Draft','Returned'),can_review=doc.kind=='QCExclusion' and doc.reviewer==frappe.session.user and doc.author!=frappe.session.user and professional() and doc.status=='Pending Review'))
    if doc.kind=='QCCheck':result['hits']=S.records(['QCHit'],{'source_doctype':S.RECORD,'source_name':doc.name},1,limit=2000)['rows']
    if doc.kind=='QCHit' and v.get('source_refs'):
        current,gap=safe_source(v['source_refs'][0]);result['current_source']=current;result['source_gap']=gap
        result['issue_names']=[r['name'] for r in S.records(['QCIssue'],{'company':doc.company},1,limit=2000)['rows'] if r['content'].get('finding_key')==v['finding_key']]
    return result

def preview(action,data):
    access()
    if action=='qc_run':
        window(data);return dict(company=data.get('company'),starts_on=data.get('starts_on'),ends_on=data.get('ends_on'),rules=[S.public(S.read(n,kind='QCRule')) for n in data.get('rule_names',[])],note='确认后建立后台检查批次；结果预览不会自动生成整改问题。')
    return detail(data['name'])

def run_batch(name):
    batch=frappe.get_doc(S.RECORD,name);actor=batch.author;previous=frappe.session.user
    try:
        frappe.set_user(actor);access(True, batch.company, value(batch).get('department',''))
        batch=S.read(name,True,kind='QCCheck')
        if batch.status not in ('Queued','Failed'):return
        data=value(batch);batch.status='Running';S.save(batch,'Check Started');frappe.db.commit()
        results=[];gaps=[]
        for entry in data['rules']:
            r=S.read(entry['name'],kind='QCRule')
            if r.content_digest!=entry['digest']:frappe.throw('规则快照摘要已变化。')
            calc=calculate(entry['definition'],data,entry['candidates'],data['as_of'])
            for row in calc['rows']:
                if row.get('hit'):
                    key=digest([row['source_ref']['doctype'],row['source_ref']['name'],r.name,data['starts_on'],data['ends_on']])
                    existing=frappe.get_all(S.RECORD,filters={'kind':'QCHit','source_name':batch.name},pluck='name',limit_page_length=2001)
                    found=next((n for n in existing if value(S.read(n)).get('finding_key')==key),None)
                    if not found:
                        hit=S.create('QCHit',row['title'],dict(row,rule_name=r.name,rule_digest=r.content_digest,rule_type=entry['definition']['rule_type'],finding_key=key,check_at=data['as_of'],starts_on=data['starts_on'],ends_on=data['ends_on'],source_refs=[row['source_ref']]),batch.company,patient=row.get('patient') or '',encounter=row.get('encounter_key') or '',episode=row.get('patient_episode') or '',source_doctype=S.RECORD,source_name=batch.name,status='Pending Confirmation')
                        found=hit.name
                    row['hit_name']=found
            results.append(dict(rule_name=r.name,**calc));gaps.extend(calc['gaps'])
        batch=S.read(name,True);data['results']=results;data['gaps']=gaps;data['completed_at']=str(now_datetime())
        data['source_refs']=[ref for result in results for ref in result['source_refs']]
        batch.status='Partial' if gaps else 'Succeeded';put(batch,data,'Check Completed');frappe.db.commit()
    except Exception:
        frappe.db.rollback()
        # Keep the original query scope and never classify an exception as a clinical defect.
        batch=frappe.get_doc(S.RECORD,name);batch.status='Failed';data=value(batch);data['error']='检查失败，原输入范围已保留；请按原批次重试。'
        put(batch,data,'Check Failed');frappe.db.commit();frappe.log_error(title='V10 quality check failed')
    finally:frappe.set_user(previous)

def command(action,data,request):
    access(True)
    if action=='qc_run':
        access(True,data.get('company',''),data.get('department',''));start,end=window(data)
        names=data.get('rule_names') or []
        if not names or len(names)>30:frappe.throw('请选择1至30个已生效检查规则。')
        rules=[]
        for name in names:
            rule=S.read(name,True,kind='QCRule');v=current_rule(rule)
            if rule.company!=data['company']:S.deny()
            rules.append(dict(name=name,digest=rule.content_digest,definition=v,candidates=candidates(v,dict(data,starts_on=start,ends_on=end))))
        content=dict(company=data['company'],department=data.get('department') or '',patient=data.get('patient') or '',starts_on=start,ends_on=end,as_of=str(now_datetime()),rules=rules)
        doc=S.create('QCCheck','质控检查 '+start+' 至 '+end,content,data['company'],status='Queued')
        frappe.enqueue('rehab.document_v10_quality.run_batch',name=doc.name,enqueue_after_commit=True,queue=frappe.conf.get('rehab_document_queue') or 'long',job_id='document-v10-check-'+doc.name)
    elif action=='qc_retry':
        doc=S.read(data['name'],True,kind='QCCheck');version(doc,data.get('expected_modified'))
        if doc.author!=frappe.session.user or doc.status!='Failed':S.deny()
        doc.status='Queued';S.save(doc,'Check Retry')
        frappe.enqueue('rehab.document_v10_quality.run_batch',name=doc.name,enqueue_after_commit=True,queue=frappe.conf.get('rehab_document_queue') or 'long',job_id='document-v10-check-'+doc.name+'-'+request)
    elif action=='qc_generate_issues':
        checked(confirm,data.get('confirmed'));doc=S.read(data['name'],True,kind='QCCheck');version(doc,data.get('expected_modified'))
        if doc.status not in ('Succeeded','Partial'):frappe.throw('检查未完成，不能确认生成问题。')
        hits=S.records(['QCHit'],{'source_doctype':S.RECORD,'source_name':doc.name},1,limit=2000)['rows'];chosen=set(data.get('hit_names') or [x['name'] for x in hits]);created=[]
        if chosen-{x['name'] for x in hits}:S.deny('所选命中不属于本次批次。')
        frappe.db.sql('select name from `tabCompany` where name=%s for update',(doc.company,))
        for row in hits:
            if row['name'] not in chosen:continue
            hit=S.read(row['name'],True);h=value(hit)
            if hit.status=='Excluded':continue
            issues=S.records(['QCIssue'],{'company':doc.company},1,limit=2000)['rows']
            old=next((i for i in issues if i['content'].get('finding_key')==h['finding_key']),None)
            if old:created.append(old['name'])
            else:
                issue=S.create('QCIssue',hit.title,dict(hit_snapshot=h,hit_name=hit.name,finding_key=h['finding_key'],source_refs=h.get('source_refs',[]),rounds=[],reminders=[]),hit.company,patient=hit.patient or '',encounter=hit.encounter_key or '',episode=hit.patient_episode or '',source_doctype=S.RECORD,source_name=hit.name,status='Unassigned');created.append(issue.name)
            hit.status='Issue Created';S.save(hit,'Issue Linked')
        S.log(doc,'Issues Confirmed',canonical(created));return dict(S.public(doc),issue_names=created),S.refs_for(doc),{}
    elif action=='qc_exclusion_save':
        hit=S.read(data['hit'],kind='QCHit');h=value(hit);evidence=[]
        for ref in data.get('evidence') or []:
            s=source(ref,hit.patient,hit.encounter_key);evidence.append(ref_of(s))
        content=dict(hit_name=hit.name,hit_digest=hit.content_digest,rule_digest=h['rule_digest'],reason=checked(text,data.get('reason'),'误报说明',False),evidence=evidence,source_refs=h.get('source_refs',[])+evidence)
        if data.get('name'):
            doc=S.read(data['name'],True,kind='QCExclusion');version(doc,data.get('expected_modified'))
            if doc.author!=frappe.session.user or doc.status not in ('Draft','Returned') or value(doc)['hit_name']!=hit.name:S.deny()
            put(doc,content,'Exclusion Draft Saved')
        else:doc=S.create('QCExclusion','误报复核 '+hit.title,content,hit.company,patient=hit.patient or '',encounter=hit.encounter_key or '',source_doctype=S.RECORD,source_name=hit.name)
    else:
        doc=S.read(data['name'],True,kind='QCExclusion');version(doc,data.get('expected_modified'));v=value(doc);hit=S.read(v['hit_name'],True,kind='QCHit')
        if v['hit_digest']!=hit.content_digest:frappe.throw('命中证据已变化，请重新核查。')
        if action=='qc_exclusion_submit':
            checked(confirm,data.get('confirmed'))
            if doc.author!=frappe.session.user or doc.status not in ('Draft','Returned'):S.deny()
            if not v.get('evidence') or not v.get('reason'):frappe.throw('误报复核须提供理由和来源证据。')
            reviewer=S.staff(data.get('reviewer'),doc.patient,doc.encounter_key,doc.company,professional=True)
            if reviewer==doc.author:S.deny('误报申请人不能自行复核。')
            doc.reviewer=reviewer;doc.status='Pending Review';doc.submitted_at=now_datetime();S.save(doc,'Exclusion Submitted')
        elif action=='qc_exclusion_review':
            checked(confirm,data.get('confirmed'));checked(independent,doc.author,'',doc.reviewer,frappe.session.user,doc.status)
            if not professional():S.deny()
            note=checked(text,data.get('note'),'复核意见');decision=data.get('decision')
            if decision not in ('approve','return'):frappe.throw('复核决定无效。')
            for ref in v['evidence']:
                current=source(ref,doc.patient,doc.encounter_key)
                if current['digest']!=ref['digest'] or current['modified']!=ref.get('modified'):frappe.throw('证据版本已变化，请退回重新核对。')
            doc.status='Approved' if decision=='approve' else 'Returned';doc.reviewed_at=now_datetime();S.save(doc,'Exclusion '+decision,note)
            if decision=='approve':
                hit.status='Excluded';S.save(hit,'False Positive Excluded',doc.name)
                for row in S.records(['QCIssue'],{'company':doc.company},1,limit=2000)['rows']:
                    if row['content'].get('finding_key')!=value(hit)['finding_key'] or row['status']=='Closed':continue
                    issue=S.read(row['name'],True);iv=value(issue)
                    if issue.responsible==frappe.session.user:S.deny('整改责任人不能同时批准该问题的误报排除。')
                    iv['approved_exclusion']=doc.name;issue.reviewer=frappe.session.user;issue.status='Approved'
                    put(issue,iv,'False Positive Review Approved',doc.name)
        else:frappe.throw('质控操作无效。')
    return S.public(doc),S.refs_for(doc),{}
