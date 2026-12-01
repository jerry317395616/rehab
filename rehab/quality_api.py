"""Audited hospital aggregates; no invented clinical denominator or automatic upload."""
from rehab.function_access import business_whitelist
import csv,io,json,hashlib,uuid,urllib.request,urllib.error
import frappe
from datetime import date
from rehab.permissions import is_manager
from frappe.utils import now_datetime,sanitize_html
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.knowledge_permissions import reviewer,staff
from rehab.knowledge_rules import confirmation
from rehab.protocol_api import checked,actor_lock,request_key,version
from rehab.protocol_permissions import fields_allowed
from rehab.screening_api import atomic
from rehab.screening_rules import canonical,screening_operation,text
from rehab.quality_catalog import VERSION,VARIABLES,METRICS,PDF_URL,PDF_SHA,SOURCE_PAGE,NHC_PDF_URL,GOAL_URL,GOAL_SHA,GOAL_PAGE
from rehab.quality_rules import REPORT,EVENT,CHECK,normalize,calculate,frozen_definition
from rehab.quality_permissions import reader,writer,scope,permission

FIELDS=['name','title','company','department','period_start','period_end','catalog_version','catalog','status','created_by','last_edited_by','reviewer','review_requested_at','reviewed_by','reviewed_at','review_note','content_digest','correction_of','source_dataset','operand_mapping','modified']


def access():
    if not reader():frappe.throw('仅授权的康复质控人员可以访问填报和分析。',frappe.PermissionError)


def read(dt,name,lock=False):
    access();name=checked(text,name,'编号')
    doc=frappe.get_doc(dt,name,for_update=lock);doc.check_permission('read')
    if not permission(doc,'read'):frappe.throw('无权读取当前机构或科室的质控记录。',frappe.PermissionError)
    required={REPORT:set(FIELDS)-{'name','modified'}|{'content_json','definition_json','result_json'},EVENT:{'actor','action','reason','event_time'},CHECK:{'source','status','checked_at','observed_sha256','note'}}[dt]
    if not fields_allowed(dt,required):frappe.throw('缺少质控工作台所需的记录字段读取权限。',frappe.PermissionError)
    if dt==REPORT and doc.get('operand_mapping') and not fields_allowed(REPORT,{'mapping_json','mapping_digest'}):frappe.throw('缺少映射快照字段读取权限。',frappe.PermissionError)
    return doc


def save(doc):
    with screening_operation('quality'):
        doc.insert(ignore_permissions=True) if doc.is_new() else doc.save(ignore_permissions=True)
    return doc


def event(doc,action,reason):
    save(frappe.get_doc(dict(doctype=EVENT,report=doc.name,actor=frappe.session.user,action=action,reason=reason,event_time=now_datetime(),content_digest=doc.content_digest)))


def result(doc):
    catalog_state='Built-in'
    if doc.catalog:
        from rehab.quality_version_api import current_state
        catalog_state=current_state(doc.catalog)
    usable_version=catalog_state in ('Built-in','Approved')
    mapping_state='Not used'
    if doc.get('operand_mapping'):
        from rehab.quality_mapping_api import read as read_mapping
        mapping_state=read_mapping(doc.operand_mapping).status
        usable_version=usable_version and mapping_state=='Approved'
    author=doc.status=='Draft' and writer() and (doc.created_by==frappe.session.user or is_manager())
    source_state='Manual'
    if doc.source_dataset:
        from rehab.quality_data_api import check_dataset,read as read_data
        from rehab.quality_data_rules import DATASET
        origin=read_data(DATASET,doc.source_dataset)
        source_state=check_dataset(doc.source_dataset)['state'] if origin.review_status=='Approved' else 'Source not approved'
    return dict(report={k:doc.get(k) for k in FIELDS},content=json.loads(doc.content_json),definition=json.loads(doc.definition_json),metrics=json.loads(doc.result_json),
        can_edit=author and usable_version and not doc.source_dataset,can_submit=author and usable_version,
        can_review=usable_version and doc.status=='In Review' and doc.reviewer==frappe.session.user and reviewer() and frappe.session.user not in (doc.created_by,doc.last_edited_by),
        can_withdraw=doc.status=='Approved' and writer() and (is_manager() or frappe.session.user in (doc.created_by,doc.reviewed_by)),
        can_recall=doc.status=='In Review' and writer() and (is_manager() or doc.created_by==frappe.session.user),
        can_copy=usable_version and writer() and not doc.source_dataset and doc.status in ('Approved','Superseded','Withdrawn'),catalog_state=catalog_state,mapping_state=mapping_state,data_mode='Frozen native cohort and verified resources' if doc.source_dataset else 'Hospital verified aggregates',source_state=source_state,regulatory_connection='Not Configured')


def require_current_mapping(doc):
    if not doc.get('operand_mapping'):return
    from rehab.quality_data_api import require_ready
    from rehab.quality_mapping_api import require_usable
    _,data=require_ready(doc.source_dataset)
    mapping,catalog,definition,value=require_usable(doc.operand_mapping,doc.company,str(doc.period_start),str(doc.period_end),data,True)
    if catalog.name!=doc.catalog or digest(definition)!=doc.definition_digest or mapping.mapping_digest!=doc.mapping_digest or digest(value)!=doc.mapping_digest:
        frappe.throw('报表的映射或指标版本快照已变化。')


@business_whitelist()
def get_options(company=None,department=None):
    access();people=[]
    if company and not scope(company,department):frappe.throw('无权读取该机构或科室的质控范围。',frappe.PermissionError)
    if company and writer():
        for row in frappe.get_all('User',filters={'enabled':1,'user_type':'System User'},fields=['name','full_name'],limit_page_length=5000):
            if reviewer(row.name) and scope(company,department,row.name):people.append(row)
    return dict(companies=frappe.get_list('Company',fields=['name'],limit_page_length=500),reviewers=people,can_create=writer(),version=VERSION,
        variables=VARIABLES,metrics=METRICS,source_page=SOURCE_PAGE,source_primary_pdf=NHC_PDF_URL,source_sha256=PDF_SHA,goal_page=GOAL_PAGE,data_mode='Hospital verified aggregates',regulatory_connection='Not Configured')


@business_whitelist()
def get_reports(company=None,department=None,status=None,page=1):
    access();page=checked(int,page)
    if not 1<=page<=10000:frappe.throw('页码无效。')
    fs={k:v for k,v in (('company',company),('department',department),('status',status)) if v}
    if status and status not in ('Draft','In Review','Approved','Superseded','Withdrawn'):frappe.throw('质控状态无效。')
    rows=frappe.get_list(REPORT,filters=fs,fields=FIELDS,order_by='period_end desc,creation desc',limit_start=(page-1)*20,limit_page_length=21)
    return dict(reports=rows[:20],page=page,has_more=len(rows)>20)


@business_whitelist()
def get_report(name):return result(read(REPORT,name))


def assign_content(doc,content):
    definition=json.loads(doc.definition_json);value=checked(normalize,content,definition);doc.title=sanitize_html(value['title']);doc.period_start=value['start'];doc.period_end=value['end'];doc.catalog_version=value['catalog_version']
    doc.content_json=canonical(value);doc.content_digest=digest(value);doc.result_json=canonical(calculate(value,definition))
    return value


@business_whitelist(methods=['POST'])
@atomic
def create_report(company,department,content,request_id,correction_of=None,catalog=None):
    access()
    if not writer() or not scope(company,department):frappe.throw('当前账号不能在该范围填报。',frappe.PermissionError)
    actor_lock();key=request_key('quality-report',request_id);original=read(REPORT,correction_of) if correction_of else None
    from rehab.quality_version_api import usable
    incoming=checked(json.loads,content) if isinstance(content,str) else content
    if not isinstance(incoming,dict):frappe.throw('质控内容无效。')
    if original:
        if catalog and catalog!=original.catalog:frappe.throw('修订不能改变指标版本。')
        catalog=original.catalog
        definition=json.loads(original.definition_json)
    elif catalog:
        definition=json.loads(usable(catalog,company,incoming.get('start'),incoming.get('end'),True).definition_json)
    else:definition=frozen_definition()
    value=checked(normalize,incoming,definition)
    if catalog:
        current=usable(catalog,company,value['start'],value['end'],True)
        if current.definition_digest!=digest(definition):frappe.throw('已审核指标版本摘要不一致。')
    payload=digest([company,department,value,correction_of,catalog] if catalog else [company,department,value,correction_of])
    prior=frappe.db.get_value(REPORT,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('此请求编号已用于其他填报内容。')
        return get_report(prior.name)
    if correction_of:
        if original.source_dataset:frappe.throw('来源绑定报表须通过新的核验数据集建立修订，不能转为手填原始量。')
        if original.company!=company or (original.department or '')!=(department or '') or original.status not in ('Approved','Withdrawn','Superseded'):frappe.throw('修订必须引用同范围的已归档报表。')
        before=json.loads(original.content_json)
        if any(before[k]!=value[k] for k in ('start','end','scope','basis','catalog_version')):frappe.throw('修订不能改变期间和统计口径；新期间须新建填报。')
    doc=frappe.get_doc(dict(doctype=REPORT,company=company,department=department,catalog=catalog,status='Draft',created_by=frappe.session.user,last_edited_by=frappe.session.user,
        definition_json=canonical(definition),definition_digest=digest(definition),request_key=key,request_digest=payload,correction_of=correction_of))
    assign_content(doc,value);save(doc);event(doc,'Created','建立人工核验汇总草稿；未连接监管平台。');return get_report(doc.name)


@business_whitelist(methods=['POST'])
@atomic
def update_report(name,expected_modified,content):
    actor_lock();doc=read(REPORT,name,True);version(doc,expected_modified)
    if not result(doc)['can_edit']:frappe.throw('仅草稿作者或管理者可以修改。',frappe.PermissionError)
    value=checked(normalize,content,json.loads(doc.definition_json))
    if doc.catalog:
        from rehab.quality_version_api import usable
        if usable(doc.catalog,doc.company,value['start'],value['end'],True).definition_digest!=doc.definition_digest:frappe.throw('指标版本摘要不一致。')
    if doc.correction_of:
        original=json.loads(read(REPORT,doc.correction_of).content_json)
        if any(original[k]!=value[k] for k in ('start','end','scope','basis','catalog_version')):frappe.throw('修订不能改变统计期间与口径。')
    assign_content(doc,value);doc.last_edited_by=frappe.session.user;save(doc);event(doc,'Edited','修改未提交草稿。');return get_report(doc.name)


@business_whitelist(methods=['POST'])
@atomic
def change_report(name,expected_modified,action,reason,assigned_reviewer=None,data_confirmed=False,version_confirmed=False):
    actor_lock();doc=read(REPORT,name,True);version(doc,expected_modified);reason=checked(text,reason,'审核说明',2000);caps=result(doc)
    if action in ('submit','approve'):require_current_mapping(doc)
    if action in ('submit','approve') and doc.catalog:
        from rehab.quality_version_api import usable
        if usable(doc.catalog,doc.company,doc.period_start,doc.period_end,True).definition_digest!=doc.definition_digest:frappe.throw('指标版本摘要不一致。')
    if action=='submit' and caps['can_submit']:
        if doc.source_dataset:
            from rehab.quality_data_api import require_ready
            require_ready(doc.source_dataset)
        if assigned_reviewer in (doc.created_by,doc.last_edited_by) or not reviewer(assigned_reviewer) or not scope(doc.company,doc.department,assigned_reviewer) or not _visible_link(REPORT,name,assigned_reviewer):frappe.throw('须指定独立且可读取该范围及全部来源的临床审核人。')
        if any(m['state']=='Missing' for m in json.loads(doc.result_json)):frappe.throw('原始量尚不完整，不能提交指标报表。')
        doc.status='In Review';doc.reviewer=assigned_reviewer;doc.review_requested_at=now_datetime();doc.review_cycle=uuid.uuid4().hex
    elif action in ('approve','return') and caps['can_review']:
        if action=='approve':
            if doc.source_dataset:
                from rehab.quality_data_api import require_ready
                require_ready(doc.source_dataset)
            if not checked(confirmation,data_confirmed,'原始来源完整性') or not checked(confirmation,version_confirmed,'定义适用性'):frappe.throw('须确认数据范围、来源核验及所用定义在该期间适用。')
            value=json.loads(doc.content_json);identity=digest([doc.company,doc.department or '',value['start'],value['end'],value['scope'],value['basis'],value['catalog_version']])
            frappe.db.sql('select name from tabCompany where name=%s for update nowait',(doc.company,))
            current=frappe.db.sql(f'select name from `tab{REPORT}` where active_key=%s for update',(identity,),as_dict=True)
            if current:
                if current[0].name!=doc.correction_of:frappe.throw('同一期间与口径已有审核版，请通过原报表建立修订。')
                old=read(REPORT,current[0].name,True);old.status='Superseded';old.active_key=None;save(old);event(old,'Superseded','经过独立审核的修订已发布。')
            doc.status='Approved';doc.active_key=identity;doc.reviewed_by=frappe.session.user;doc.reviewed_at=now_datetime()
        else:doc.status='Draft';doc.reviewer=None
    elif action=='recall' and caps['can_recall']:doc.status='Draft';doc.reviewer=None
    elif action=='withdraw' and caps['can_withdraw']:doc.status='Withdrawn';doc.active_key=None
    else:frappe.throw('当前权限或报表状态不允许此操作。',frappe.PermissionError)
    doc.review_note=reason;save(doc);event(doc,action,reason);return get_report(doc.name)


@business_whitelist()
def get_history(name):
    doc=read(REPORT,name)
    return frappe.get_list(EVENT,filters={'report':doc.name},fields=['actor','action','reason','event_time','content_digest'],order_by='creation desc',limit_page_length=100)


@business_whitelist(methods=['POST'])
def export_report(name):
    doc=read(REPORT,name)
    if doc.status!='Approved':frappe.throw('仅当前审核版可以导出正式院内核验文件。')
    require_current_mapping(doc)
    if doc.source_dataset:
        from rehab.quality_data_api import require_ready
        require_ready(doc.source_dataset)
    if doc.catalog:
        from rehab.quality_version_api import usable
        if usable(doc.catalog,doc.company,doc.period_start,doc.period_end,True).definition_digest!=doc.definition_digest:frappe.throw('指标版本摘要不一致。')
    data=json.loads(doc.content_json);result_rows=json.loads(doc.result_json);output=io.StringIO(newline='');writer_csv=csv.writer(output)
    writer_csv.writerow(['机构','科室','开始日期','结束日期','统计范围','统计口径','定义版本','代码','指标','分子','分母','结果','单位','状态','分子来源','分母来源','填报人','审核人','审核时间','监管连接'])
    for m in result_rows:
        values=[doc.company,doc.department or '机构范围',data['start'],data['end'],data['scope'],data['basis'],doc.catalog_version,m['code'],m['title'],m['n'],m['d'],m['result'] or '',m['unit'],m['state'],data['variables'][m['numerator']]['reference'],data['variables'][m['denominator']]['reference'],doc.created_by,doc.reviewed_by,str(doc.reviewed_at),'未接通；通用核验CSV']
        writer_csv.writerow(["'"+str(v) if str(v).lstrip().startswith(('=','+','-','@','\t','\r')) else str(v) for v in values])
    return dict(filename='康复质控-'+str(doc.period_end)+'.csv',content='\ufeff'+output.getvalue(),definition_digest=doc.definition_digest,content_digest=doc.content_digest,regulatory_connection='Not Configured')


@business_whitelist()
def get_trend(company,metric,department=None,from_date=None,to_date=None,catalog_version=None):
    access()
    if not scope(company,department):frappe.throw('无权查看此质控范围。',frappe.PermissionError)
    metric=checked(text,metric,'指标代码',60);catalog_version=checked(text,catalog_version or VERSION,'指标版本',80)
    fs=dict(company=company,status='Approved',department=department or ['is','not set'],catalog_version=catalog_version)
    first=checked(date.fromisoformat,from_date) if from_date else None;last=checked(date.fromisoformat,to_date) if to_date else None
    if first and last and first>last:frappe.throw('报表结束日期筛选范围无效。')
    if first and last:fs['period_end']=['between',[str(first),str(last)]]
    elif first:fs['period_end']=['>=',str(first)]
    elif last:fs['period_end']=['<=',str(last)]
    reports=frappe.get_list(REPORT,filters=fs,fields=['name'],order_by='period_end',limit_page_length=501)
    if len(reports)>500:frappe.throw('分析超过500份报表，请缩小范围。')
    rows=[]
    for row in reports:
        doc=read(REPORT,row.name);content=json.loads(doc.content_json);value=next((x for x in json.loads(doc.result_json) if x['code']==metric),None)
        if value is None:continue
        state=result(doc)
        rows.append(dict(name=doc.name,start=content['start'],end=content['end'],scope=content['scope'],basis=content['basis'],version=doc.catalog_version,source_state=state['source_state'],catalog_state=state['catalog_state'],mapping_state=state['mapping_state'],**value))
    return dict(rows=rows,note='仅展示所选定义版本；期间或人群可能交叉，不合并分子分母、不平均百分比。')


class FixedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        raise urllib.error.URLError('Source redirect requires review')


@business_whitelist(methods=['POST'])
def check_source(company,source):
    access()
    if not writer() or not _visible_link('Company',company):frappe.throw('仅质控维护人员可以比对来源。',frappe.PermissionError)
    known={'national-2022':(PDF_URL,PDF_SHA),'national-2022-nhc':(NHC_PDF_URL,PDF_SHA),'goal-2026':(GOAL_URL,GOAL_SHA)}
    if not isinstance(source,str) or source not in known:frappe.throw('仅支持已登记的官方来源；不接收任意URL。')
    url,expected=known[source];status='Unavailable';observed='';note='来源暂不可用；未能确认该文件，也不能据此声称已获得最新版。'
    try:
        request=urllib.request.Request(url,headers={'User-Agent':'RehabQualitySourceCheck/1.0'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({}),FixedRedirect()).open(request,timeout=12) as response:data=response.read(8*1024*1024+1)
        if not data.startswith(b'%PDF-') or len(data)>8*1024*1024:raise ValueError('Invalid source')
        observed=hashlib.sha256(data).hexdigest();status='Matched' if observed==expected else 'Changed'
        note='已比对登记文件；不代表已检索所有后续发布。' if status=='Matched' else '登记URL的内容已变化，须核对版本；不会自动替换临床公式。'
    except (urllib.error.URLError,ValueError,TimeoutError,OSError):pass
    from rehab.knowledge_api import fresh_authority
    with fresh_authority():
        access()
        if not writer() or not _visible_link('Company',company):frappe.throw('比对期间机构或质控维护权限已变化。',frappe.PermissionError)
    doc=save(frappe.get_doc(dict(doctype=CHECK,company=company,source=source,actor=frappe.session.user,checked_at=now_datetime(),status=status,expected_sha256=expected,observed_sha256=observed,note=note)))
    return dict(name=doc.name,source=source,status=status,checked_at=doc.checked_at,note=note,observed_sha256=observed)


@business_whitelist()
def get_source_checks(company):
    access()
    return frappe.get_list(CHECK,filters={'company':company},fields=['name','source','status','checked_at','observed_sha256','note'],order_by='creation desc',limit_page_length=30)


@business_whitelist()
def trend_options(company,department=None):
    access()
    if not scope(company,department):frappe.throw('无权查看此质控范围。',frappe.PermissionError)
    from rehab.quality_version_api import list_catalogs,read as read_catalog
    choices=[dict(version=VERSION,code=m['code'],title=m['title']) for m in METRICS]
    for item in list_catalogs(company):
        if item.status not in ('Approved','Withdrawn'):continue
        doc=read_catalog(item.name)
        choices.extend(dict(version=doc.version,code=m['code'],title=m['title']) for m in json.loads(doc.definition_json)['metrics'])
    return choices
