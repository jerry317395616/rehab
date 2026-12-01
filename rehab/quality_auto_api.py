"""Durable, bounded extraction of public candidate attachments; never approves policy."""
from rehab.function_access import business_whitelist
import copy,hashlib,json
import frappe
from frappe.utils import now_datetime
from redis.exceptions import LockError
from rehab.assessment_rules import digest
from rehab.protocol_api import checked
from rehab.quality_discovery_api import check_company,fetch,fetch_notice
from rehab.quality_discovery_rules import parse_pdf,source_url
from rehab.quality_notice_rules import attachments as xinjiang_attachments
from rehab.quality_sx_notice_rules import attachments as shaanxi_attachments
from rehab.quality_national_notice_rules import attachments as national_attachments
from urllib.parse import urlsplit
from rehab.quality_watch_api import RUN,verified as verify_run
from rehab.quality_auto_rules import SCHEMA,MAX_ATTEMPTS,initial,add_attachments,final_status,outcome
from rehab.screening_rules import canonical,screening_operation,text

BATCH='Rehab Quality Auto Batch'
EVIDENCE='Rehab Quality Auto Evidence'

def batch(name,lock=False):
    doc=frappe.get_doc(BATCH,name,for_update=lock)
    try:value=json.loads(doc.state_json)
    except (ValueError,TypeError):frappe.throw('提取任务内容损坏。')
    if value.get('schema')!=SCHEMA or canonical(value)!=doc.state_json or digest(value)!=doc.state_digest:
        frappe.throw('提取任务摘要不一致。')
    return doc,value

def evidence(name):
    doc=frappe.get_doc(EVIDENCE,checked(text,name,'提取记录编号'))
    try:value=json.loads(doc.extraction_json)
    except (ValueError,TypeError):frappe.throw('提取内容损坏。')
    if (source_url(doc.source_url)!=doc.source_url or doc.source_key!=digest([doc.source_url,doc.sha256]) or
        canonical(value)!=doc.extraction_json or digest(value)!=doc.extraction_digest):
        frappe.throw('提取记录摘要不一致。')
    return doc,value

def ensure_batch():
    # Oldest completed observation across both independent sources; no complete
    # run is silently skipped or merged with another source's baseline.
    rows=frappe.db.sql(f"""select source,name,creation from (
      select 'xinjiang' as source,r.name,r.creation from `tab{RUN}` r left join `tab{BATCH}` b on b.watch_run=r.name where r.status='Completed' and b.name is null
      union all
      select 'shaanxi' as source,r.name,r.creation from `tabRehab Quality Regional Watch Run` r left join `tab{BATCH}` b on b.regional_watch_run=r.name where r.status='Completed' and b.name is null
      union all
      select 'national' as source,r.name,r.creation from `tabRehab Quality National Watch Run` r left join `tab{BATCH}` b on b.national_watch_run=r.name where r.status in ('Completed','Partial') and b.name is null
    ) observed order by creation asc,name asc limit 1""",as_dict=True)
    if not rows:return None
    row=rows[0]
    if row.source=='national':
        from rehab.quality_national_watch_api import verified as verify_national
        run,value=verify_national(row.name);binding={'national_watch_run':run.name}
    elif row.source=='shaanxi':
        from rehab.quality_sx_watch_api import verified as verify_regional
        run,value=verify_regional(row.name);binding={'regional_watch_run':run.name}
    else:run,value=verify_run(row.name);binding={'watch_run':run.name}
    refs=value.get('registered_references',[]) if row.source=='national' else []
    state=initial(value['notices'],row.source=='national' and run.status!='Completed',refs)
    with screening_operation('quality_auto'):
        doc=frappe.get_doc(dict(doctype=BATCH,**binding,status='Queued' if state['tasks'] else final_status(state),
                                state_json=canonical(state),state_digest=digest(state))).insert(ignore_permissions=True)
    frappe.db.commit();return doc.name


def pending_batch():
    rows=frappe.get_all(BATCH,filters={'status':['in',['Queued','Processing']]},fields=['name'],order_by='creation asc,name asc',limit_page_length=1)
    return rows[0].name if rows else None

def save_batch(doc,state):
    doc.status=final_status(state);doc.state_json=canonical(state);doc.state_digest=digest(state);doc.last_step_at=now_datetime()
    with screening_operation('quality_auto'):doc.save(ignore_permissions=True)

def create_evidence(url,sha,parsed):
    key=digest([url,sha]);name=frappe.db.get_value(EVIDENCE,{'source_key':key},'name')
    if name:
        doc,_=evidence(name)
        if doc.source_url!=url or doc.sha256!=sha:frappe.throw('已有提取来源不一致。')
        return name
    with screening_operation('quality_auto'):
        return frappe.get_doc(dict(doctype=EVIDENCE,source_key=key,source_url=url,sha256=sha,observed_at=now_datetime(),
                                   extraction_json=canonical(parsed),extraction_digest=digest(parsed))).insert(ignore_permissions=True).name

def process_batch(name):
    """One network/parse unit; caller holds the site-wide extraction lock."""
    doc,state=batch(name,True)
    index=next((i for i,t in enumerate(state['tasks']) if t['status']=='Pending'),None)
    if index is None:
        save_batch(doc,state);frappe.db.commit();return
    active=state['tasks'][index]
    if active['attempts']>=MAX_ATTEMPTS:
        active.update(status='Failed',error=active['error'] or 'Interrupted')
        save_batch(doc,state);frappe.db.commit();return
    # Record the attempt before external IO. A killed worker cannot retry the
    # same permanently stalled attachment forever without advancing the queue.
    active['attempts']+=1;active['error']='AttemptStarted'
    save_batch(doc,state);old_digest=doc.state_digest;task=dict(active);frappe.db.commit()
    payload=None;sha=None;error=''
    try:
        if task['kind']=='Notice':
            host=urlsplit(task['url']).netloc
            parser=shaanxi_attachments if host=='sxwjw.shaanxi.gov.cn' else national_attachments if host=='www.nhc.gov.cn' else xinjiang_attachments
            payload=parser(fetch_notice(task['url']),task['url'])
        elif task['kind']=='PDF':
            raw=fetch(task['url']);sha=hashlib.sha256(raw).hexdigest()
            key=digest([task['url'],sha]);prior=frappe.db.get_value(EVIDENCE,{'source_key':key},'name')
            if prior:evidence(prior);payload=None
            else:payload=parse_pdf(raw)
        else:raise ValueError('不支持的任务类型。')
    except Exception as exc:error=type(exc).__name__
    # No database lock is held during external IO; the Redis lock spans this commit.
    frappe.db.rollback();doc,current=batch(name,True)
    if doc.state_digest!=old_digest or current['tasks'][index]!=task:frappe.throw('自动提取任务发生并发变化，请重试。')
    active=current['tasks'][index]
    if not error:
        frappe.db.savepoint('quality_auto_step')
        try:
            if task['kind']=='Notice':
                revised=copy.deepcopy(current)
                add_attachments(revised,task['url'],payload)
                current=revised;active=current['tasks'][index]
            else:
                key=digest([task['url'],sha]);prior=frappe.db.get_value(EVIDENCE,{'source_key':key},'name')
                if prior:evidence(prior);record=prior
                elif payload is not None:record=create_evidence(task['url'],sha,payload)
                else:raise ValueError('已有证据已消失。')
        except (ValueError,TypeError,KeyError,frappe.ValidationError) as exc:
            frappe.db.rollback(save_point='quality_auto_step');error=type(exc).__name__
    outcome(active,not error,error,record if not error and task['kind']=='PDF' else '',started=True)
    save_batch(doc,current);frappe.db.commit()

def work():
    if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:return
    lock=frappe.cache.lock('rehab-quality-auto:'+frappe.local.site,timeout=360,blocking_timeout=0)
    if not lock.acquire(blocking=False):return
    try:
        ensure_batch();name=pending_batch()
        if name:process_batch(name)
    finally:
        try:lock.release()
        except LockError:pass

def enqueue():
    return frappe.enqueue('rehab.quality_auto_api.work',queue='long',timeout=300,job_id='rehab-quality-auto-extract-v1',deduplicate=True)

def has_work():
    if frappe.db.exists(BATCH,{'status':['in',['Queued','Processing']]}):return True
    rows=frappe.db.sql(f"""select name from (
      select r.name from `tab{RUN}` r left join `tab{BATCH}` b on b.watch_run=r.name where r.status='Completed' and b.name is null
      union all select r.name from `tabRehab Quality Regional Watch Run` r left join `tab{BATCH}` b on b.regional_watch_run=r.name where r.status='Completed' and b.name is null
      union all select r.name from `tabRehab Quality National Watch Run` r left join `tab{BATCH}` b on b.national_watch_run=r.name where r.status in ('Completed','Partial') and b.name is null
    ) pending limit 1""")
    return bool(rows)

def tick():
    if not frappe.conf.maintenance_mode and not frappe.conf.pause_scheduler and has_work():enqueue()

@business_whitelist(methods=['POST'])
def request(company):
    check_company(company,True)
    if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:frappe.throw('站点维护或调度暂停，暂不能提取。')
    if not has_work():return dict(queued=False,note='当前没有待处理的自动提取步骤。')
    job=enqueue();return dict(queued=bool(job),note='已请求处理一个步骤；可刷新提取进度。')

@business_whitelist(methods=['POST'])
def get_batch(company,watch_run):
    check_company(company);run,_=verify_run(watch_run)
    name=frappe.db.get_value(BATCH,{'watch_run':run.name},'name')
    if not name:return dict(available=False,note='自动提取尚未开始，或观察不完整。')
    doc,value=batch(name)
    return dict(available=True,name=doc.name,status=doc.status,last_step_at=doc.last_step_at,state=value,
                note='自动提取仅是公开转载的未审核线索；适用性、原文及版本需独立核对。')

@business_whitelist(methods=['POST'])
def get_evidence(company,name):
    check_company(company);doc,value=evidence(name)
    return dict(name=doc.name,source_url=doc.source_url,sha256=doc.sha256,observed_at=doc.observed_at,extraction=value,
                note='逐页文本、候选代码均未经临床复核，不代表最新版。')

@business_whitelist(methods=['POST'])
def same_content_sources(company,name):
    check_company(company);doc,_=evidence(name)
    rows=frappe.get_all(EVIDENCE,filters={'sha256':doc.sha256},fields=['name','source_url','sha256','observed_at'],order_by='observed_at desc,name desc',limit_page_length=51)
    return dict(sources=rows[:50],has_more=len(rows)>50,sha256=doc.sha256,
        note='仅按文件字节 SHA-256 一致分组；不同摘要可能仍是同一文件的不同版本，不自动合并或确认政策适用。')


@business_whitelist(methods=['POST'])
def get_regional_batch(company,watch_run):
    check_company(company)
    from rehab.quality_sx_watch_api import verified as verify_regional
    run,_=verify_regional(watch_run)
    name=frappe.db.get_value(BATCH,{'regional_watch_run':run.name},'name')
    if not name:return dict(available=False,note='陕西自动提取尚未开始，或观察不完整。')
    doc,value=batch(name)
    return dict(available=True,name=doc.name,status=doc.status,last_step_at=doc.last_step_at,state=value,
        note='陕西公开附件为未审核线索；必须核对原文、适用性并独立复核。')

@business_whitelist(methods=['POST'])
def get_national_batch(company,watch_run):
    check_company(company)
    from rehab.quality_national_watch_api import verified as verify_national
    run,_=verify_national(watch_run)
    name=frappe.db.get_value(BATCH,{'national_watch_run':run.name},'name')
    if not name:return dict(available=False,note='国家来源自动提取尚未开始。')
    doc,value=batch(name)
    return dict(available=True,name=doc.name,status=doc.status,last_step_at=doc.last_step_at,state=value,
        note='国家公开附件为未审核线索；观察范围不完整或访问受限时不能据此判断是否存在更新。')
