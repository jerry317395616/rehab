"""Independent bounded watch of Shaanxi provincial public health notices."""
from rehab.function_access import business_whitelist
import json,urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import frappe
from frappe.utils import now_datetime
from redis.exceptions import LockError
from rehab.assessment_rules import digest
from rehab.knowledge_api import fresh_authority
from rehab.protocol_api import checked
from rehab.quality_discovery_api import check_company,fetch_notice
from rehab.quality_sx_notice_rules import SX_SECTIONS,PAGES,SCHEMA,listing_url,search_pages,notice_url,notices,attachments,consolidate,compare
from rehab.screening_rules import canonical,screening_operation,text

RUN='Rehab Quality Regional Watch Run'
SCOPE='仅观察陕西省卫健委三个公开栏目前两页，标题匹配可能遗漏；不代表全国完整或最新版，也不自动认定临床适用。'

def verified(name):
    doc=frappe.get_doc(RUN,checked(text,name,'观察记录编号'))
    try:value=json.loads(doc.content_json)
    except (ValueError,TypeError):frappe.throw('陕西来源观察记录内容损坏。')
    if value.get('schema')!=SCHEMA or digest(value)!=doc.content_digest or canonical(value)!=doc.content_json:
        frappe.throw('陕西来源观察记录摘要不一致。')
    return doc,value

def latest_complete():
    rows=frappe.get_all(RUN,filters={'status':'Completed'},fields=['name'],order_by='creation desc,name desc',limit_page_length=1)
    if not rows:return None,None
    doc,value=verified(rows[0].name)
    expected=[dict(section=s,page=p) for s in SX_SECTIONS for p in PAGES]
    if value.get('failed_pages') or value.get('completed_pages')!=expected:raise ValueError('历史观察范围不完整。')
    return doc,value

def inspect_pages(entries):
    # Only fixed public HTTP and pure parsing run in threads. Frappe session,
    # authorization and database access remain on the caller thread.
    def inspect(entry):
        section,page=entry
        try:return (section,page,notices(fetch_notice(listing_url(section,page)),section,page),None)
        except Exception as exc:return (section,page,None,type(exc).__name__)
    with ThreadPoolExecutor(max_workers=min(3,len(entries))) as pool:
        return list(pool.map(inspect,entries))

def scan():
    if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:return
    lock=frappe.cache.lock('rehab-quality-sx-watch:'+frappe.local.site,timeout=240,blocking_timeout=0)
    if not lock.acquire(blocking=False):return
    try:
        started=now_datetime();pages=[];failures=[]
        for section,page,rows,error in inspect_pages([(s,p) for s in SX_SECTIONS for p in PAGES]):
            if error:failures.append(dict(section=section,page=page,reason=error))
            else:pages.append((section,page,rows))
        frappe.db.rollback()
        try:current=consolidate(pages)
        except ValueError:current=[];failures.append(dict(section='Baseline',page=0,reason='InconsistentPageData'))
        previous=None;changes=None
        if not failures:
            try:
                prior,old=latest_complete()
                if prior:previous=prior.name;changes=compare(old['notices'],current)
            except (ValueError,KeyError,TypeError,frappe.ValidationError):failures.append(dict(section='Baseline',page=0,reason='BaselineIntegrity'))
        value=dict(schema=SCHEMA,sections=list(SX_SECTIONS),pages=list(PAGES),completed_pages=[dict(section=s,page=p) for s,p,_ in pages],
                   failed_pages=failures,notices=current,previous=previous,changes=changes)
        with screening_operation('quality_sx_watch'):
            frappe.get_doc(dict(doctype=RUN,started_at=started,finished_at=now_datetime(),status='Partial' if failures else 'Completed',
                content_json=canonical(value),content_digest=digest(value))).insert(ignore_permissions=True)
        frappe.db.commit()
    finally:
        try:lock.release()
        except LockError:pass

def enqueue():
    return frappe.enqueue('rehab.quality_sx_watch_api.scan',queue='long',timeout=180,job_id='rehab-quality-sx-watch-v1',deduplicate=True)

def tick():
    if not frappe.conf.maintenance_mode and not frappe.conf.pause_scheduler:enqueue()

@business_whitelist(methods=['POST'])
def request_scan(company):
    check_company(company,True)
    if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:frappe.throw('站点维护或调度暂停，暂不能检查。')
    recent=frappe.get_all(RUN,fields=['finished_at'],order_by='creation desc,name desc',limit_page_length=1)
    if recent and recent[0].finished_at and now_datetime()-recent[0].finished_at<timedelta(minutes=1):return dict(queued=False,note='最近一分钟已有检查结果，请刷新后查看。')
    job=enqueue();return dict(queued=bool(job),note='已请求陕西公开栏目检查；请刷新查看结果。')

@business_whitelist(methods=['POST'])
def list_runs(company):
    check_company(company)
    return frappe.get_all(RUN,fields=['name','started_at','finished_at','status'],order_by='creation desc,name desc',limit_page_length=20)

@business_whitelist(methods=['POST'])
def get_run(company,name):
    check_company(company);doc,value=verified(name)
    return dict(name=doc.name,started_at=doc.started_at,finished_at=doc.finished_at,status=doc.status,content=value,
        stale=now_datetime()-doc.finished_at>timedelta(hours=30),scope=SCOPE)

@business_whitelist(methods=['POST'])
def search_history(company,section,start,end):
    check_company(company,True)
    entries=checked(search_pages,section,start,end)
    result=inspect_pages(entries)
    with fresh_authority():check_company(company,True)
    return dict(pages=[dict(page=page,status='Failed' if error else 'Completed',notices=rows or [],error=error or '')
        for _,page,rows,error in result],scope='仅查询所选陕西栏目与页码，并按标题筛选；失败页未完成，不代表无通知，也不能确认最新版。')


@business_whitelist(methods=['POST'])
def notice_attachments(company,notice):
    check_company(company,True)
    try:url=notice_url(notice);rows=attachments(fetch_notice(url),url)
    except (urllib.error.URLError,TimeoutError,OSError,ValueError):frappe.throw('陕西卫健委通知不可用或格式变化，未完成附件检索。')
    with fresh_authority():check_company(company,True)
    return dict(notice_url=url,attachments=rows,scope='仅识别该页面中登记栏目下的 PDF 链接；请人工核对来源、正文与适用性。')
