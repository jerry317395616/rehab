"""Current actor, knowledge, delegated patient plan and approved model scope."""
from rehab.function_access import business_functions
import json
import frappe
from frappe.utils import today
from rehab.assistant_rules import POLICY,SESSION,TURN,MODES,normalize_policy,retrieve
from rehab.patient_portal_rules import canonical,digest
from rehab.protocol_api import checked
from rehab.protocol_permissions import fields_allowed
from rehab.assessment_api import _visible_link
from rehab.knowledge_permissions import staff,reviewer,public_article
from rehab.knowledge_rules import ARTICLE,normalize as normalize_article
from rehab.permissions import is_manager
from rehab.insurance_sources import own_fields
from rehab.insurance_case_rules import select_version
from rehab.assistant_provider import settings,ProviderUnavailable

KFIELDS={'company','version','status','audience','category','impairment','public_access','review_due_on','reviewed_by','reviewed_at','content_json','content_digest','title'}


def deny(message='当前账号没有康复助手或本次引用来源的完整权限。'):frappe.throw(message,frappe.PermissionError)


def manager():return staff() and is_manager() and (frappe.session.user=='Administrator' or 'System Manager' in business_functions())


def clinical_admin(user=None):
    user=user or frappe.session.user
    return staff(user) and reviewer(user) and (user=='Administrator' or 'System Manager' in business_functions(user))


def staff_scope(company):
    if not isinstance(company,str) or not company or company!=company.strip() or len(company)>140:frappe.throw('须选择明确的单一机构编号。')
    if not staff() or not fields_allowed('Company',{'name'}) or not _visible_link('Company',company):deny()


def access_fields(dt,issuer=None):
    fields={f.fieldname for f in frappe.get_meta(dt).fields}
    if not own_fields(dt,fields,issuer):deny()


def scope(company,mode,grant=None):
    if mode not in MODES:frappe.throw('助手场景无效。')
    if grant:
        from rehab.patient_portal_api import own
        g,_=own(grant)
        if g.company!=company or mode not in ('Education','Plan'):deny()
        return g
    staff_scope(company)
    if mode=='Plan':deny('本人计划解读请从已核对的患者服务授权进入。')
    return None


def session(name,lock=False):
    from rehab.patient_portal_rules import text
    name=checked(text,name,'助手会话编号')
    if not frappe.db.exists(SESSION,{'name':name,'created_by':frappe.session.user}):deny()
    d=frappe.get_doc(SESSION,name,for_update=lock)
    if d.created_by!=frappe.session.user:deny()
    g=scope(d.company,d.mode,d.patient_access)
    if d.audience!=('Patient' if g else 'Staff'):deny()
    access_fields(SESSION,g.granted_by if g else None)
    return d,g


def knowledge(name,company,patient=False):
    d=frappe.get_doc(ARTICLE,name)
    if d.company!=company or d.status!='Published' or not d.reviewed_by or not d.reviewed_at or str(d.review_due_on or '')<today():frappe.throw('知识版本未发布、已替代、已撤回或复核期限已过。')
    if patient:
        if not public_article(d):deny()
    elif not fields_allowed(ARTICLE,KFIELDS) or not _visible_link(ARTICLE,d.name) or not d.has_permission('read'):deny()
    v=checked(normalize_article,json.loads(d.content_json))
    if canonical(v)!=d.content_json or digest(v)!=d.content_digest or any(bool(d.get(k))!=v[k] if k=='public_access' else str(d.get(k) or '')!=str(v[k] or '') for k in ('title','audience','category','impairment','public_access','review_due_on')):frappe.throw('知识冻结内容及当前用途、公开范围或复核日期不一致。')
    return dict(name=d.name,version=d.version,digest=d.content_digest,content=v,audience=d.audience)


def policy_source(v):
    staff_scope(v['company']);_,provider=settings(v['processing_location'])
    articles=[knowledge(n,v['company']) for n in v['articles']]
    if {'Education','Plan'}&set(v['modes']) and not any(x['audience']=='Education' and x['content']['public_access'] for x in articles):frappe.throw('患者知识或计划场景须包含至少一份有效、明确允许公开的宣教版本。')
    from rehab.assistant_guides import version_digest
    from rehab.assistant_rules import contract_digest
    return dict(provider=provider,articles=[{k:d[k] for k in ('name','version','digest','audience')} for d in articles],application_guides_digest=version_digest() if 'Workflow' in v['modes'] else None,prompt_contract_digest=contract_digest())


def current_policy(company):
    rows=frappe.get_all(POLICY,filters={'company':company},fields=['name','version','status','valid_from','valid_to','review_due_on','reviewed_at'],order_by='version',limit_page_length=1001)
    if len(rows)>1000:frappe.throw('助手口径超过完整版本范围。')
    selected=checked(select_version,rows,today(),today(),require_review=True);d=frappe.get_doc(POLICY,selected['name']);v=checked(normalize_policy,json.loads(d.content_json))
    if canonical(v)!=d.content_json or digest(v)!=d.content_digest or v['company']!=company or digest(json.loads(d.source_json))!=d.source_digest:frappe.throw('助手审核口径摘要不一致。')
    _,p=settings(v['processing_location'])
    frozen=json.loads(d.source_json)
    if p!=frozen['provider']:frappe.throw('模型服务配置已变化，须重新独立审核后使用。')
    from rehab.assistant_rules import contract_digest
    if frozen.get('prompt_contract_digest')!=contract_digest():frappe.throw('模型处理约束已变化，须重新独立审核使用口径。')
    if 'Workflow' in v['modes']:
        from rehab.assistant_guides import version_digest
        if frozen.get('application_guides_digest')!=version_digest():frappe.throw('软件操作说明已变化，须重新审核流程助手使用口径。')
    # This internal configuration check returns no private article metadata to
    # the caller. Content selection below still enforces every original scope.
    for expected in frozen['articles']:
        current=frappe.db.get_value(ARTICLE,expected['name'],['company','version','status','content_digest','review_due_on'],as_dict=True)
        if not current or current.company!=company or current.version!=expected['version'] or current.status!='Published' or current.content_digest!=expected['digest'] or str(current.review_due_on or '')<today():frappe.throw('获授权知识集合已变化或到期，须重新独立审核模型使用口径。')
    return d,v


def corpus(company,mode,grant=None,article_names=None):
    scope(company,mode,grant)
    if mode=='Workflow' and article_names==[]:
        from rehab.assistant_guides import documents
        return documents()
    patient=bool(grant);filters=dict(company=company,status='Published',review_due_on=['>=',today()])
    filters['audience']='Education' if mode=='Education' or patient else ['in',['Professional','Education']]
    if patient:filters.update(public_access=1)
    if article_names is not None:filters['name']=['in',article_names or ['__none__']]
    rows=(frappe.get_all if patient else frappe.get_list)(ARTICLE,filters=filters,pluck='name',order_by='name',limit_page_length=201)
    if len(rows)>200:frappe.throw('有效知识超过200份完整在线检索范围，请限定获授权知识集合。')
    if not patient and not fields_allowed(ARTICLE,KFIELDS):deny()
    docs=[knowledge(n,company,patient) for n in rows]
    if mode=='Workflow':
        from rehab.assistant_guides import documents
        docs+=documents()
    return docs


def plan_passages(grant):
    from rehab.patient_portal_sources import timeline
    result=timeline(grant,'plans',1)
    if result['has_more']:frappe.throw('本人计划超过完整在线解读范围，请先在患者记录中核对范围。')
    out=[]
    for i,row in enumerate(result['rows']):
        if row['status']=='Cancelled':continue
        # Patient/doctor/room IDs and free clinical notes are not sent to a model.
        content={k:int(row[k]) if k=='sessions_planned' else str(row[k] or '') for k in ('therapy_type','sessions_planned','start_date','end_date','frequency','status')}
        out.append(dict(id='P'+str(i+1),source=row['name'],source_type='Rehab Order',title='本人的原有康复计划',version=1,digest=digest(content),key='plan',start=0,text=canonical(content)))
    if len(out)>20:frappe.throw('本人计划超过20项完整在线解读范围。')
    return out


def recent_questions(d,sequence=None):
    filters={'session':d.name,'created_by':d.created_by,'status':['in',['Ready','Declined']]}
    if sequence is not None:filters['sequence']=['<',sequence]
    rows=frappe.get_all(TURN,filters=filters,fields=['question'],order_by='sequence desc',limit_page_length=2)
    return [r.question for r in reversed(rows)]


def context(d,question,sequence=None):
    _,g=session(d.name);p,v=current_policy(d.company)
    if d.mode not in v['modes']:deny('本机构尚未审核启用这一助手场景。')
    docs=corpus(d.company,d.mode,d.patient_access,v['articles']);frozen={x['name']:x for x in json.loads(p.source_json)['articles']}
    for x in docs:
        if x.get('source_type')=='Application Guide':continue
        if x['name'] not in frozen or any(x[k]!=frozen[x['name']][k] for k in ('version','digest','audience')):frappe.throw('知识版本已变化，须重新审核模型处理授权。')
    history=recent_questions(d,sequence);spare=max(0,4000-len(question));retrieval_question=question+('\n'+'\n'.join(history))[:spare]
    passages=checked(retrieve,retrieval_question,docs,5)
    if g and d.mode=='Plan':passages+=plan_passages(g)
    if len(passages)>25:frappe.throw('引用资料超过完整模型上下文范围。')
    return dict(policy=p.name,policy_content_digest=p.content_digest,policy_source_digest=p.source_digest,provider_digest=digest(json.loads(p.source_json)['provider']),processing_location=v['processing_location'],mode=d.mode,history=history,history_digest=digest(history),passages=passages,grant_digest=digest([g.name,g.status,str(g.expires_on),g.consent_digest,g.granted_by]) if g else None)
