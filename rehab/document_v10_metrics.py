"""Versioned quality definitions, reproducible calculations and scoped evidence packs."""
import base64,csv,hashlib,io,json,zipfile
from urllib.parse import quote
import frappe
from frappe.utils import now_datetime,get_datetime
from rehab import document_v10_store as S, document_v10_quality as Q
from rehab.protocol_api import checked,version
from rehab.document_v10_qc_rules import definition,text,confirm,independent

ACTIONS={'metric_save','metric_trial','metric_submit','metric_review','metric_withdraw','metric_disable','metric_report','metric_package_preview','metric_package_generate'}

def caps(doc):
    me=frappe.session.user;edit=Q.writer() and doc.kind=='QCRule' and doc.author==me and doc.status in ('Draft','Returned')
    return dict(can_edit=edit,can_revise=doc.kind=='QCRule' and Q.writer() and doc.status in ('Effective','Scheduled','Disabled','Superseded'),can_trial=edit,can_submit=edit,can_review=doc.kind=='QCRule' and doc.status=='Pending Review' and doc.reviewer==me and doc.author!=me and Q.professional(),can_withdraw=doc.kind=='QCRule' and doc.author==me and doc.status=='Pending Review',can_disable=doc.kind=='QCRule' and doc.status in ('Effective','Scheduled') and Q.professional() and doc.reviewer==me,can_report=doc.kind=='QCRule' and doc.status=='Effective' and Q.writer(),can_package=Q.writer(),can_download=doc.kind=='QCPackage' and doc.author==me and doc.status=='Generated')

def queue(filters,page=1):
    Q.list_access(filters)
    kind=filters.get('kind') or 'QCRule'
    if kind not in ('QCRule','QCTrial','QCReport','QCPackage'):frappe.throw('指标清单类型无效。')
    result=S.records([kind],filters,page)
    for row in result['rows']:row['capabilities']=caps(S.read(row['name']))
    result['capabilities']=dict(can_create=Q.writer(),can_package=Q.writer())
    return result

def detail(name):
    Q.access();doc=S.read(name)
    if doc.kind not in ('QCRule','QCTrial','QCReport','QCPackage'):frappe.throw('不是指标、报表或评审材料对象。')
    if doc.kind=='QCPackage' and doc.author!=frappe.session.user:S.deny('评审包仅供原申请人按批准范围下载。')
    result=dict(record=S.public(doc),content=Q.value(doc),history=S.history(doc),capabilities=caps(doc))
    if doc.kind=='QCRule':
        result['versions']=S.records(['QCRule'],{'company':doc.company},1,limit=2000)['rows']
        result['versions']=[r for r in result['versions'] if r['root_record']==doc.root_record]
        result['trials']=S.records(['QCTrial'],{'source_doctype':S.RECORD,'source_name':name},1,limit=2000)['rows']
    if doc.kind=='QCPackage':result['download_url']='/api/method/rehab.document_v10_api.download_package?name='+quote(doc.name)
    if doc.kind=='QCReport' and doc.status in ('Succeeded','Partial'):result['download_url']='/api/method/rehab.document_v10_api.download_report?name='+quote(doc.name)
    return result

def clinical_export_rights(ref):
    """Every clinical item keeps its native export gate, even inside a review ZIP."""
    from rehab.document_v10_signing import export_allowed,native_output_rights
    item=Q.source(ref)
    if ref['doctype']==S.RECORD:
        if not export_allowed(S.read(ref['name'])):S.deny('临床来源的调阅权限不包含独立导出权。')
    else:native_output_rights(ref['doctype'],ref['name'],'export')
    from rehab.case_note_api import output_permission
    output_permission('Patient',item['patient'],'export',item.get('company'))
    return item

def material(ref):
    if ref.get('doctype')=='Rehab Knowledge Article':
        from rehab import knowledge_api as K,knowledge_sources as KS
        from rehab.knowledge_rules import ARTICLE,MEDIA
        from rehab.knowledge_media import storage_path
        article=KS.row(K.read(ARTICLE,ref['name']),KS.CONTENT_FIELDS|KS.REVIEW_FIELDS|{'version'})
        if article.status!='Published' or not KS.published(article):frappe.throw('材料须为当前有效、已发布的知识来源。')
        if not frappe.has_permission(ARTICLE,'export'):S.deny('已获正文阅读权，但尚无该类材料导出权。')
        body=KS.content(article);attachments=[]
        for link in article.media:
            media=KS.row(K.read(MEDIA,link.media),KS.MEDIA_BYTES|{'title','rights_basis','rights_note'})
            if not frappe.has_permission(MEDIA,'export'):S.deny('缺少关联素材的独立导出权。')
            if media.contains_patient_information!='No':S.deny('含患者信息或信息状态未知的知识素材不能作为普通培训材料归集。')
            raw=storage_path(media.storage_key).read_bytes()
            if len(raw)>10*1024*1024 or hashlib.sha256(raw).hexdigest()!=media.sha256 or media.sha256!=link.sha256:frappe.throw('素材版本、校验值或材料体积不符合本次归集范围。')
            attachments.append(dict(name=media.name,title=media.title,sha256=media.sha256,mime_type=media.mime_type,extension=media.extension,bytes_base64=base64.b64encode(raw).decode('ascii')))
        payload=dict(title=article.title,category=article.category,version=article.version,published_at=str(article.published_at),content=body,attachments=attachments)
        return dict(doctype=ARTICLE,name=article.name,title=article.title,category=article.category,company=article.company,patient='',encounter_key='',digest=article.content_digest,modified=str(article.modified),payload=payload,source_refs=[])
    if ref.get('doctype')==S.RECORD:
        doc=S.read(ref['name'])
        if doc.kind in ('QCRule','QCReport','QCIssue'):
            Q.access(company=doc.company,department=Q.value(doc).get('department',''))
            for source_ref in Q.value(doc).get('source_refs',[]):clinical_export_rights(source_ref)
            return dict(doctype=S.RECORD,name=doc.name,title=doc.title,company=doc.company,patient=doc.patient,encounter_key=doc.encounter_key,digest=doc.content_digest,modified=str(doc.modified),payload=S.public(doc),source_refs=Q.value(doc).get('source_refs',[]))
    item=clinical_export_rights(ref)
    return dict(item,payload=item,source_refs=[Q.ref_of(item)])

def material_options(data):
    Q.access(company=data.get('company',''),department=data.get('department',''))
    from rehab import knowledge_api as K
    from rehab.knowledge_rules import ARTICLE
    fs={'company':data['company'],'status':'Published'}
    if data.get('category'):fs['category']=data['category']
    rows=[];term=str(data.get('search') or '').casefold()
    for name in frappe.get_list(ARTICLE,filters=fs,pluck='name',order_by='modified desc',limit_page_length=501):
        doc=K.read(ARTICLE,name)
        if term and term not in (doc.title+' '+doc.category).casefold():continue
        rows.append(dict(doctype=ARTICLE,name=doc.name,title=doc.title,category=doc.category,status=doc.status,version=doc.version,modified=str(doc.modified),export_allowed=bool(frappe.has_permission(ARTICLE,'export'))))
    if len(rows)>500:frappe.throw('材料候选超过500项，请缩小分类或检索范围。')
    return dict(rows=rows)

def package_preview(data):
    Q.access(True,data.get('company',''))
    records=data.get('records') or []
    if not records or len(records)>100:frappe.throw('请选择1至100项明确来源的材料。')
    purpose=checked(text,data.get('purpose'),'材料用途');items=[];gaps=[]
    for ref in records:
        try:
            item=material(ref)
            if item['company']!=data['company']:S.deny()
            if ref.get('digest') and ref['digest']!=item['digest']:frappe.throw('材料来源版本已变化。')
            items.append(item)
        except (frappe.PermissionError,frappe.ValidationError,frappe.DoesNotExistError):
            # A caller-supplied identifier may be echoed, but never private source text.
            gaps.append(dict(name=ref.get('name'),doctype=ref.get('doctype'),reason='来源缺失、版本变化或当前未获授权，未纳入材料包。'))
    excluded=[]
    for item in data.get('excluded') or []:
        excluded.append(dict(name=checked(text,item.get('name'),'排除对象'),reason=checked(text,item.get('reason'),'排除原因')))
    return dict(items=items,gaps=gaps,excluded=excluded,purpose=purpose,company=data['company'],as_of=str(now_datetime()),scope_digest=Q.digest([[(i['doctype'],i['name'],i['digest']) for i in items],excluded,purpose,data['company']]))

def preview(action,data):
    Q.access()
    if action=='metric_material_options':return material_options(data)
    if action in ('metric_package_preview','metric_package_generate'):return package_preview(data)
    if action in ('metric_trial','metric_report'):
        doc=S.read(data['name'],kind='QCRule');Q.window(data)
        return dict(rule=S.public(doc),starts_on=data.get('starts_on'),ends_on=data.get('ends_on'),note='确认后创建独立计算任务，试算不会发送正式消息或改写临床数据。')
    return detail(data['name'])

def calculate_job(name):
    doc=frappe.get_doc(S.RECORD,name);previous=frappe.session.user
    try:
        frappe.set_user(doc.author);Q.access(True,doc.company,Q.value(doc).get('department',''))
        doc=S.read(name,True)
        if doc.status not in ('Queued','Failed'):return
        v=Q.value(doc);doc.status='Running';S.save(doc,'Calculation Started');frappe.db.commit()
        rule=S.read(v['rule_name'],kind='QCRule')
        if rule.content_digest!=v['rule_digest']:frappe.throw('计算规则版本已变化。')
        result=Q.calculate(v['definition'],v,v['candidates'],v['as_of'])
        doc=S.read(name,True);v.update(result);v['completed_at']=str(now_datetime());doc.status='Partial' if result['gaps'] else 'Succeeded'
        Q.put(doc,v,'Calculation Completed');frappe.db.commit()
    except Exception:
        frappe.db.rollback();Q.fail_job(name,'计算失败或授权已变化，原规则、时间窗及输入清单已保留。');frappe.log_error(title='V10 quality calculation failed')
    finally:frappe.set_user(previous)

def command(action,data,request):
    Q.access(True)
    if action=='metric_save':
        content=checked(definition,data);title=checked(text,data.get('title'),'规则名称',True,160)
        company=data.get('company');Q.access(True,company,content.get('department',''))
        S.staff(content['responsible'],company=company);S.staff(content['warning']['recipient'],company=company)
        if data.get('name'):
            doc=S.read(data['name'],True,kind='QCRule');version(doc,data.get('expected_modified'))
            if not caps(doc)['can_edit'] or doc.company!=company:S.deny()
            doc.title=title;Q.put(doc,content,'Rule Draft Saved')
        else:
            prior=S.read(data['previous'],True,kind='QCRule') if data.get('previous') else None
            if prior and prior.status not in ('Effective','Scheduled','Disabled','Superseded'):frappe.throw('请选择已审核的历史规则建立新版本。')
            if prior and Q.value(prior)['rule_code']!=content['rule_code']:frappe.throw('新版本不能改变原规则编码。')
            doc=S.create('QCRule',title,content,company,previous=prior.name if prior else None,responsible=content['responsible'])
    elif action in ('metric_trial','metric_report'):
        rule=S.read(data['name'],True,kind='QCRule');version(rule,data.get('expected_modified'));content=Q.value(rule)
        if action=='metric_trial' and not caps(rule)['can_trial']:S.deny()
        if action=='metric_report':Q.current_rule(rule)
        start,end=Q.window(data);kind='QCTrial' if action=='metric_trial' else 'QCReport'
        inputs=dict(company=rule.company,department=content.get('department',''),starts_on=start,ends_on=end)
        v=dict(inputs,rule_name=rule.name,rule_digest=rule.content_digest,definition=content,as_of=str(now_datetime()),candidates=Q.candidates(content,inputs),reason=checked(text,data.get('reason'),'计算原因',False))
        doc=S.create(kind,('规则试算 ' if kind=='QCTrial' else '质控报表 ')+rule.title,v,rule.company,source_doctype=S.RECORD,source_name=rule.name,status='Queued')
        frappe.enqueue('rehab.document_v10_metrics.calculate_job',name=doc.name,enqueue_after_commit=True,queue=frappe.conf.get('rehab_document_queue') or 'long',job_id='document-v10-calc-'+doc.name)
    elif action in ('metric_package_preview','metric_package_generate'):
        content=package_preview(data)
        if action=='metric_package_preview':return content,[dict(kind='company',name=content['company'])],{}
        checked(confirm,data.get('confirmed'))
        if content['gaps']:frappe.throw('存在缺项或未授权材料，请调整范围并说明排除原因后重新预览。')
        if not content['items']:frappe.throw('没有可生成的授权材料。')
        expected=data.get('scope_digest')
        if expected and expected!=content['scope_digest']:frappe.throw('批准材料范围或版本已变化，请重新预览。')
        content['source_refs']=[r for i in content['items'] for r in i['source_refs']]
        content['material_refs']=[dict(doctype=i['doctype'],name=i['name']) for i in content['items']]
        if len(Q.canonical(content).encode('utf-8'))>20*1024*1024:frappe.throw('材料包超过20MiB，请拆分归集范围。')
        content['request_id']=request;content['approved_by']=frappe.session.user
        doc=S.create('QCPackage',checked(text,data.get('title'),'评审任务名称',True,160),content,data['company'],status='Generated')
        return dict(S.public(doc),download_url='/api/method/rehab.document_v10_api.download_package?name='+quote(doc.name)),S.refs_for(doc),{}
    else:
        doc=S.read(data['name'],True,kind='QCRule');version(doc,data.get('expected_modified'));v=Q.value(doc)
        if action=='metric_submit':
            if not caps(doc)['can_submit']:S.deny()
            checked(confirm,data.get('confirmed'));note=checked(text,data.get('note'),'发布申请说明')
            frappe.db.sql('select name from `tabRehab Document Workspace` where name=%s for update',(doc.root_record,))
            competing=frappe.get_all(S.RECORD,filters={'kind':'QCRule','root_record':doc.root_record,'status':['in',['Pending Review','Scheduled']]},pluck='name',limit_page_length=10)
            if any(n!=doc.name for n in competing):frappe.throw('本规则已有待审或待生效版本，请先处理原版本。')
            trials=S.records(['QCTrial'],{'source_name':doc.name,'source_doctype':S.RECORD,'status':'Succeeded'},1,limit=2000)['rows']
            trial=next((r for r in trials if r['content']['rule_digest']==doc.content_digest and r['content'].get('denominator',0)>0),None)
            if not trial:frappe.throw('须先完成当前规则版本的有样本且无缺口试算。')
            reviewer=S.staff(data.get('reviewer'),company=doc.company,professional=True)
            if reviewer==doc.author:frappe.throw('申请人与独立专业审核人必须为不同真实人员。')
            if not Q.scope(doc.company,v.get('department',''),reviewer):S.deny('请选择具有本机构及本次科室质控范围的独立专业审核人。')
            from rehab.patient_portal_api import as_user
            with as_user(reviewer):S.read(trial['name'],kind='QCTrial')
            doc.reviewer=reviewer;doc.status='Pending Review';doc.submitted_at=now_datetime();S.save(doc,'Rule Submitted',note);S.notify(doc,reviewer,'质控规则待独立专业审核')
        elif action=='metric_review':
            checked(confirm,data.get('confirmed'));checked(independent,doc.author,'',doc.reviewer,frappe.session.user,doc.status)
            if not Q.professional():S.deny()
            decision=data.get('decision');note=checked(text,data.get('note'),'专业审核意见')
            if decision=='approve':
                readable_trials=S.records(['QCTrial'],{'source_name':doc.name,'source_doctype':S.RECORD,'status':'Succeeded'},1,limit=2000)['rows']
                if not any(r['content']['rule_digest']==doc.content_digest and r['content'].get('denominator',0)>0 for r in readable_trials):S.deny('当前规则的试算样本已不可调阅，请恢复样本授权或退回补充后重新核验。')
                at=get_datetime(data.get('effective_at'))
                if at<now_datetime():frappe.throw('生效时间不得早于本次批准时间。')
                doc.effective_at=at;doc.status='Scheduled'
            elif decision=='return':doc.status='Returned'
            else:frappe.throw('审核决定无效。')
            doc.reviewed_at=now_datetime();S.save(doc,'Rule Review '+decision,note)
        elif action=='metric_withdraw':
            if not caps(doc)['can_withdraw']:S.deny()
            note=checked(text,data.get('note'),'撤回原因');doc.status='Draft';S.save(doc,'Rule Withdrawn',note)
        elif action=='metric_disable':
            if not caps(doc)['can_disable']:S.deny()
            note=checked(text,data.get('note'),'停用原因与影响范围');replacement=data.get('replacement')
            if not replacement:frappe.throw('请选择后续有效规则版本。')
            other=S.read(replacement,True,kind='QCRule');Q.current_rule(other)
            if other.name==doc.name or other.company!=doc.company or Q.value(other)['rule_code']!=v['rule_code']:frappe.throw('后续规则必须属于同机构和同一规则编码。')
            doc.status='Disabled';S.save(doc,'Rule Disabled',note+'；后续版本 '+replacement)
        else:frappe.throw('指标操作无效。')
    return S.public(doc),S.refs_for(doc),{}

def package_bytes(content):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as archive:
        manifest={k:v for k,v in content.items() if k not in ('items','source_refs')}
        manifest['items']=[{k:i.get(k) for k in ('doctype','name','title','digest','modified')} for i in content['items']]
        documents=[('manifest.json',manifest)];binaries=[]
        for n,item in enumerate(content['items']):
            payload=dict(item['payload']);attachments=[]
            for j,media in enumerate(payload.get('attachments',[])):
                if not media.get('bytes_base64'):continue
                filename=f'evidence-{n+1:03d}-attachment-{j+1:03d}.'+media['extension']
                binaries.append((filename,base64.b64decode(media['bytes_base64'],validate=True)))
                attachments.append(dict(name=media['name'],title=media['title'],sha256=media['sha256'],file=filename,mime_type=media['mime_type']))
            if attachments:payload['attachments']=attachments
            documents.append((f'evidence-{n+1:03d}.json',payload))
        for name,payload in documents:
            info=zipfile.ZipInfo(name,date_time=(2000,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(info,Q.canonical(payload).encode('utf-8'))
        for name,payload in binaries:
            info=zipfile.ZipInfo(name,date_time=(2000,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;archive.writestr(info,payload)
    return out.getvalue()

def download_package(name):
    Q.access();doc=S.read(name,True,kind='QCPackage')
    if doc.author!=frappe.session.user or doc.status!='Generated':S.deny()
    content=Q.value(doc)
    for saved in content['items']:
        current=material(saved)
        # Snapshot files retain original versions; authorization is current. A changed
        # live source is shown in the manifest, never silently substituted in the ZIP.
        if current['company']!=doc.company:S.deny()
    payload=package_bytes(content);sha=hashlib.sha256(payload).hexdigest()
    S.log(doc,'Package Downloaded',Q.canonical(dict(sha256=sha,bytes=len(payload),scope_digest=content['scope_digest'])))
    frappe.local.response.filename='review-package-'+doc.name+'.zip'
    frappe.local.response.filecontent=payload;frappe.local.response.type='download';frappe.local.response.display_content_as='attachment'
    frappe.local.response.content_type='application/zip'

def download_report(name):
    Q.access();doc=S.read(name,True,kind='QCReport')
    if doc.status not in ('Succeeded','Partial'):frappe.throw('报表尚未生成。')
    content=Q.value(doc)
    for row in content.get('rows',[]):
        if not row.get('unavailable'):clinical_export_rights(row['source_ref'])
    out=io.StringIO(newline='');writer=csv.writer(out)
    writer.writerow(['规则版本','统计起始','统计截止','数据时点','源类型','源编号','是否纳入分母','是否计入分子','判断依据'])
    def safe(x):
        value=str(x or '')
        return "'"+value if value.startswith(('=','+','-','@','\t','\r')) else value
    for row in content.get('rows',[]):
        ref=row.get('source_ref') or {}
        writer.writerow([safe(x) for x in [content['rule_name'],content['starts_on'],content['ends_on'],content['as_of'],ref.get('doctype'),ref.get('name'),'是' if row.get('included') else '否','是' if row.get('numerator') else '否',row.get('reason')]])
    payload=out.getvalue().encode('utf-8-sig');S.log(doc,'Report Downloaded',Q.canonical(dict(sha256=hashlib.sha256(payload).hexdigest(),bytes=len(payload))))
    frappe.local.response.filename='quality-report-'+doc.name+'.csv';frappe.local.response.filecontent=payload
    frappe.local.response.type='download';frappe.local.response.display_content_as='attachment';frappe.local.response.content_type='text/csv; charset=utf-8'

def activate_due_rules():
    previous=frappe.session.user
    try:
        for name in frappe.get_all(S.RECORD,filters={'kind':'QCRule','status':'Scheduled','effective_at':['<=',now_datetime()]},pluck='name',limit_page_length=1000):
            doc=frappe.get_doc(S.RECORD,name)
            try:
                frappe.set_user(doc.reviewer)
                if not Q.professional():continue
                Q.current_rule(S.read(name,True));frappe.db.commit()
            except (frappe.PermissionError,frappe.ValidationError):frappe.db.rollback()
    finally:frappe.set_user(previous)
