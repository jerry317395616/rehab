"""Private actor-owned assistant sessions, explicit model consent and retrieval."""
from rehab.function_access import business_whitelist
import json
import frappe
from frappe.utils import now_datetime
from frappe.rate_limiter import rate_limit
from rehab.assistant_rules import SESSION,TURN,TERMINAL,MODES,retrieve
from rehab.assistant_sources import scope,session,context,corpus,current_policy,manager,clinical_admin,access_fields,deny,recent_questions
from rehab.assistant_provider import ProviderUnavailable,available
from rehab.assistant_policy_api import save,event
from rehab.protocol_api import checked,request_key
from rehab.patient_portal_rules import canonical,digest,text,consent,page
from rehab.screening_api import atomic


def lock_actor():
    row=frappe.db.sql('select enabled,user_type from tabUser where name=%s for update nowait',(frappe.session.user,),as_dict=True)
    if not row or not row[0].enabled or row[0].user_type not in ('System User','Website User'):deny()


def permission_fields(dt,g=None):access_fields(dt,g.granted_by if g else None)


def owned_turn(name,d):
    name=checked(text,name,'请求编号')
    if not frappe.db.exists(TURN,{'name':name,'session':d.name,'created_by':frappe.session.user}):deny()
    return frappe.get_doc(TURN,name,for_update=True)


def session_result(d):return {k:d.get(k) for k in ('name','company','title','mode','audience','status','modified')}


def turn_result(t,d,g=None):
    permission_fields(TURN,g);out={k:t.get(k) for k in ('name','sequence','status','question','started_at','completed_at','feedback','feedback_note')};out.update(answer=None,sources=[],source_current=False,error_code=t.error_code or None)
    if t.status in ('Ready','Declined') and t.answer_json and t.source_json:
        try:
            current=context(d,t.question,t.sequence)
            if digest(current)==t.source_digest:
                answer=json.loads(t.answer_json)
                if digest(answer)!=t.answer_digest:frappe.throw('助手回答证据摘要不一致。')
                out.update(answer=answer['answer'],source_current=True,sources=[{k:p[k] for k in ('id','source','title','version','text')}|{'source_type':p.get('source_type','Rehab Knowledge Article'),'source_route':p.get('source_route')} for p in current['passages'] if p['id'] in answer['citations']])
        except frappe.PermissionError:raise
        except (frappe.ValidationError,ProviderUnavailable):pass
        if not out['source_current']:out['status']='Stale';out['error_code']='SourceChanged'
    return out


@business_whitelist(methods=['POST'])
def get_options(company,mode='Professional',patient_access=None):
    g=scope(company,mode,patient_access);permission_fields(SESSION,g);state='NotAuthorized';location=None
    try:
        if not available():raise ProviderUnavailable('NotConfigured')
        p,v=current_policy(company);state='Ready' if mode in v['modes'] else 'ModeNotEnabled';location=v['processing_location']
    except ProviderUnavailable:state='NotConfigured'
    except frappe.ValidationError:pass
    return dict(model_state=state,processing_location=location,can_manage=not g and manager(),can_review=not g and clinical_admin(),modes=['Education','Plan'] if g else ['Workflow','Professional','Education'],local_search_available=True,clinical_execution_authorized=False,billing_authorized=False)


@business_whitelist(methods=['POST'])
@rate_limit(limit=30,seconds=60,user_based=True,ip_based=False)
def search(company,question,mode='Professional',patient_access=None):
    docs=corpus(company,mode,patient_access);passages=checked(retrieve,question,docs)
    return dict(kind='LocalKnowledgeSearch',model_called=False,passages=[{k:p[k] for k in ('id','source','title','version','text','source_type','source_route')} for p in passages],scope='当前有效且有权读取的知识或软件操作说明；检索摘录不是模型生成回答。')


@business_whitelist(methods=['POST'])
@atomic
def create_session(company,mode,request_id,patient_access=None,title=None):
    g=scope(company,mode,patient_access);lock_actor();permission_fields(SESSION,g)
    title=checked(text,title,'会话名称',140) if title is not None else None
    key=request_key('assistant-session',request_id);signature=digest([company,mode,patient_access]+([title] if title is not None else []))
    old=frappe.db.get_value(SESSION,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=signature:frappe.throw('同一会话请求不能改换机构、场景或本人授权。')
        return session_result(session(old.name)[0])
    d=frappe.get_doc(dict(doctype=SESSION,company=company,created_by=frappe.session.user,mode=mode,audience='Patient' if g else 'Staff',patient_access=patient_access,status='Open',title=title or {'Workflow':'业务流程帮助','Professional':'康复专业知识','Education':'康复知识咨询','Plan':'本人康复计划解读'}[mode],request_key=key,request_digest=signature));save(d);event(d,'Created','真实当前身份建立私有助手会话。');return session_result(d)


@business_whitelist(methods=['POST'])
def get_session(name,page_number=1):
    d,g=session(name);permission_fields(TURN,g);p=checked(page,page_number);rows=frappe.get_all(TURN,filters={'session':d.name},pluck='name',order_by='sequence desc',limit_start=(p-1)*10,limit_page_length=11)
    return dict(session=session_result(d),turns=[turn_result(frappe.get_doc(TURN,n),d,g) for n in reversed(rows[:10])],page=p,has_more=len(rows)>10)


@business_whitelist(methods=['POST'])
def get_sessions(company,page_number=1,patient_access=None):
    g=scope(company,'Education' if patient_access else 'Professional',patient_access);permission_fields(SESSION,g);p=checked(page,page_number);filters=dict(company=company,created_by=frappe.session.user,patient_access=patient_access or ['is','not set'])
    rows=frappe.get_all(SESSION,filters=filters,pluck='name',order_by='modified desc,name',limit_start=(p-1)*20,limit_page_length=21)
    return dict(sessions=[session_result(session(n)[0]) for n in rows[:20]],page=p,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
@rate_limit(limit=12,seconds=60,user_based=True,ip_based=False)
@atomic
def ask(name,question,request_id,confirmed=False):
    d,g=session(name,True);lock_actor();permission_fields(TURN,g);checked(consent,confirmed);question=checked(text,question,'问题',4000);key=request_key('assistant-question',request_id);signature=digest([name,question,True])
    old=frappe.db.get_value(TURN,{'request_key':key},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=signature:frappe.throw('同一提问请求不能改换会话或问题。')
        return turn_result(frappe.get_doc(TURN,old.name),d,g)
    if d.status!='Open':frappe.throw('此会话已归档，请建立新会话。')
    if frappe.db.exists(TURN,{'session':name,'status':['in',['Queued','Running']]}):frappe.throw('此会话还有问题正在处理，请等待或取消该请求。')
    try:p,v=current_policy(d.company)
    except ProviderUnavailable:frappe.throw('模型服务尚未接通，当前可使用知识检索，不会生成模拟回答。')
    if d.mode not in v['modes']:deny('本机构尚未审核启用这一助手场景。')
    agreed=dict(policy=p.name,policy_content_digest=p.content_digest,policy_source_digest=p.source_digest,processing_location=v['processing_location'],mode=d.mode,includes_own_plan=d.mode=='Plan',history_digest=digest(recent_questions(d)),question_digest=digest(question),consented_at=str(now_datetime()))
    seq=frappe.db.count(TURN,{'session':name})+1
    if seq>200:frappe.throw('本会话已达200项问题，请建立新会话。')
    t=frappe.get_doc(dict(doctype=TURN,company=d.company,created_by=frappe.session.user,session=name,sequence=seq,sequence_key=digest([name,seq]),status='Queued',question=question,data_consent=1,consent_json=canonical(agreed),consent_digest=digest(agreed),policy=p.name,request_key=key,request_digest=signature));save(t);event(t,'Queued','本人明确同意本次问题、知识及场景在已审核位置处理。')
    queue=frappe.conf.get('rehab_ai_queue') or 'long'
    if not isinstance(queue,str) or not __import__('re').fullmatch(r'[a-zA-Z0-9_-]{1,80}',queue):frappe.throw('助手任务队列配置无效。')
    frappe.enqueue('rehab.assistant_jobs.execute',queue=queue,timeout=90,enqueue_after_commit=True,job_id='rehab-ai-'+t.name,turn_name=t.name)
    return turn_result(t,d,g)


@business_whitelist(methods=['POST'])
@atomic
def cancel(name,turn_name):
    d,g=session(name,True);lock_actor();permission_fields(TURN,g);t=owned_turn(turn_name,d)
    if t.session!=d.name or t.created_by!=frappe.session.user:deny()
    if t.status not in ('Queued','Running'):frappe.throw('此问题已结束，不能重复取消。')
    t.status='Cancelled';t.completed_at=now_datetime();t.error_code='CancelledByActor';save(t);event(t,'Cancelled','提问人取消本次请求；正在处理的模型调用可能已发生，不再接受其返回回答。');return turn_result(t,d,g)


@business_whitelist(methods=['POST'])
@atomic
def archive(name):
    d,g=session(name,True);lock_actor()
    if d.status!='Open':frappe.throw('会话已归档。')
    if frappe.db.exists(TURN,{'session':name,'status':['in',['Queued','Running']]}):frappe.throw('请先取消正在处理的问题后归档。')
    d.status='Archived';save(d);event(d,'Archived','本人归档私有助手会话并保留历史。');return session_result(d)


@business_whitelist(methods=['POST'])
@atomic
def feedback(name,turn_name,value,note=''):
    d,g=session(name,True);lock_actor();permission_fields(TURN,g);t=owned_turn(turn_name,d)
    if t.session!=d.name or t.created_by!=frappe.session.user or t.status not in TERMINAL:deny()
    if value not in ('Helpful','Unhelpful'):frappe.throw('请选择有帮助或需改进。')
    t.feedback=value;t.feedback_note=checked(text,note,'反馈说明',1000,True);save(t);event(t,'Feedback','本人记录回答反馈。');return turn_result(t,d,g)
