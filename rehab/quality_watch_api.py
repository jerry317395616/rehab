"""Daily bounded observation of public notices; no automatic policy approval."""
from rehab.function_access import business_whitelist
import json
from datetime import timedelta
import frappe
from frappe.utils import now_datetime
from redis.exceptions import LockError
from rehab.assessment_rules import digest
from rehab.quality_discovery_api import check_company, fetch_notice
from rehab.quality_notice_rules import notices, page_url
from rehab.quality_watch_rules import PAGES, SCHEMA, consolidate, compare
from rehab.screening_rules import canonical, screening_operation, text
from rehab.protocol_api import checked

RUN='Rehab Quality Watch Run'

def verified(name):
    doc=frappe.get_doc(RUN,checked(text,name,'观察记录编号'))
    try:value=json.loads(doc.content_json)
    except (ValueError,TypeError):frappe.throw('来源观察记录内容损坏。')
    if value.get('schema')!=SCHEMA or digest(value)!=doc.content_digest or canonical(value)!=doc.content_json:
        frappe.throw('来源观察记录摘要不一致。')
    return doc,value

def latest_complete():
    rows=frappe.get_all(RUN,filters={'status':'Completed'},fields=['name'],order_by='creation desc, name desc',limit_page_length=1)
    if not rows:return None,None
    doc,value=verified(rows[0].name)
    if value.get('failed_pages') or value.get('pages')!=list(PAGES):raise ValueError('历史观察范围不完整。')
    return doc,value

def scan():
    """Called only by the queue; the distributed lock spans the DB commit."""
    if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:return
    lock=frappe.cache.lock('rehab-quality-watch:'+frappe.local.site,timeout=180,blocking_timeout=0)
    if not lock.acquire(blocking=False):return
    try:
        started=now_datetime();pages=[];failures=[]
        for page in PAGES:
            try:pages.append((page,notices(fetch_notice(page_url(page)),page)))
            except Exception as exc:
                # Any fetch or parser failure makes this observation incomplete.
                # Never store untrusted remote exception text in the record.
                failures.append(dict(page=page,reason=type(exc).__name__))
        # Start a fresh transaction after external requests; never compare to a stale snapshot.
        frappe.db.rollback()
        try:current=consolidate(pages)
        except ValueError:
            current=[];failures.append(dict(page=0,reason='InconsistentPageData'))
        previous=None;changes=None
        if not failures:
            try:
                prior,old=latest_complete()
                if prior:previous=prior.name;changes=compare(old['notices'],current)
            except (ValueError,KeyError,TypeError,frappe.ValidationError):failures.append(dict(page=0,reason='BaselineIntegrity'))
        value=dict(schema=SCHEMA,pages=list(PAGES),completed_pages=[p for p,_ in pages],failed_pages=failures,
                   notices=current,previous=previous,changes=changes)
        with screening_operation('quality_watch'):
            frappe.get_doc(dict(doctype=RUN,started_at=started,finished_at=now_datetime(),status='Partial' if failures else 'Completed',
                                content_json=canonical(value),content_digest=digest(value))).insert(ignore_permissions=True)
        frappe.db.commit()
    finally:
        try:lock.release()
        except LockError:pass

def enqueue():
    return frappe.enqueue('rehab.quality_watch_api.scan',queue='short',timeout=120,
                          job_id='rehab-quality-public-watch-v1',deduplicate=True)

def tick():
    if not frappe.conf.maintenance_mode and not frappe.conf.pause_scheduler:enqueue()

@business_whitelist(methods=['POST'])
def request_scan(company):
    check_company(company,True)
    if frappe.conf.maintenance_mode or frappe.conf.pause_scheduler:frappe.throw('站点维护或调度暂停，暂不能检查。')
    recent=frappe.get_all(RUN,fields=['finished_at'],order_by='creation desc, name desc',limit_page_length=1)
    if recent and recent[0].finished_at and now_datetime()-recent[0].finished_at<timedelta(minutes=1):
        return dict(queued=False,note='最近一分钟已有检查结果，请刷新后查看。')
    job=enqueue()
    return dict(queued=bool(job),note='请求已提交；如已有任务则等待其完成。请刷新检查记录查看结果。')

@business_whitelist(methods=['POST'])
def list_runs(company):
    check_company(company)
    return frappe.get_all(RUN,fields=['name','started_at','finished_at','status'],order_by='creation desc, name desc',limit_page_length=20)

@business_whitelist(methods=['POST'])
def get_run(company,name):
    check_company(company);doc,value=verified(name)
    return dict(name=doc.name,started_at=doc.started_at,finished_at=doc.finished_at,status=doc.status,content=value,
                stale=now_datetime()-doc.finished_at>timedelta(hours=30),
                scope='仅观察自治区卫健委医疗质量栏目前 3 页；不是全国完整范围，也不证明最新版。')
