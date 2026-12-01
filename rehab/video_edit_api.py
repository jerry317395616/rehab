"""Team-authorized, immutable video timelines and explicit render requests."""
from rehab.function_access import business_whitelist
import hashlib,json
from functools import wraps
import frappe
from frappe.exceptions import QueryDeadlockError,QueryTimeoutError
from frappe.utils import now_datetime
from rehab.video_edit_rules import EDIT,EVENT,normalize,CANVASES,total_ms
from rehab.video_edit_models import operation,seal,validate_record
from rehab.video_edit_sources import scope,snapshot,read,current,FIELDS,deny
from rehab.discipline_sources import read_work,can_write
from rehab.knowledge_api import fresh_authority
from rehab.patient_portal_rules import canonical,digest,text,page
from rehab.protocol_api import actor_lock,checked,request_key,version
from rehab.screening_api import atomic


def controlled_write(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        try:return fn(*args,**kwargs)
        except (QueryDeadlockError,QueryTimeoutError):
            frappe.db.rollback();frappe.throw('视频来源正在由其他操作更新，本次操作未保存。请刷新后重试。')
    return wrapped


def queue_name(site=None):return 'rehab-video-'+hashlib.sha256((site or frappe.local.site).encode()).hexdigest()[:12]


def render_configured():
    from frappe.utils.background_jobs import get_queues_timeout
    return queue_name() in get_queues_timeout() and all(__import__('os').access(n,__import__('os').X_OK) for n in ('/usr/bin/ffmpeg','/usr/bin/ffprobe','/usr/bin/prlimit'))


def save(d,action):
    if d.doctype==EDIT:d.state_digest=seal(d)
    with operation(action):d.insert(ignore_permissions=True) if d.is_new() else d.save(ignore_permissions=True)
    return d


def event(d,action,reason=''):
    return save(frappe.get_doc(dict(doctype=EVENT,edit=d.name,work=d.work,company=d.company,actor=frappe.session.user,event_time=now_datetime(),action=action,reason=reason,content_digest=d.content_digest,state_digest=d.state_digest)),'event')


def locked(name):
    # Resolve authority without opening an old video-row snapshot on the
    # writing connection while the worker is updating its real progress.
    with fresh_authority():d,*_=read(name,True)
    actor_lock();frappe.db.sql('select name from tabCompany where name=%s for update nowait',(d.company,));w,p=read_work(d.work,True)
    d=frappe.get_doc(EDIT,d.name,for_update=True)
    with fresh_authority():current(d,True)
    return d,w,p


def dto(d,value,w,p,unchanged):
    fields=('name','company','project','work','title','version','base_edit','status','created_by','queued_by','queued_at','started_at','finished_at','progress','cancel_requested','output_ms','error_code','modified')
    answer=dict(edit={k:d.get(k) for k in fields},content=value,source_current=unchanged,can_queue=d.status=='Draft' and unchanged and can_write(w,p) and w.status=='Open' and p.status=='Active',can_cancel=d.status in ('Draft','Queued','Running') and can_write(w,p) and w.status=='Open' and p.status=='Active',can_copy=can_write(w,p) and w.status=='Open' and p.status=='Active',output=None,service_accepted=False)
    if d.status=='Ready':
        from rehab.discipline_media import asset,dto as asset_dto
        answer['output']=asset_dto(asset(d.output_asset)[0])
    return answer


@business_whitelist(methods=['POST'])
def get_editor(work_name):
    with fresh_authority():
        w,p=scope(work_name)
        from rehab.discipline_media import get_assets
        from rehab.knowledge_media import maximum
        assets=get_assets(w.name)
        return dict(work=dict(name=w.name,title=w.title,project=p.name,company=p.company,status=w.status),assets=[a for a in assets['rows'] if a['media_kind']=='Video'],can_edit=can_write(w,p) and w.status=='Open' and p.status=='Active',max_file_bytes=maximum(),canvases=list(CANVASES),max_clips=12,max_duration_ms=1200000,render_available=render_configured())


@business_whitelist(methods=['POST'])
def get_edit(name):
    d,value,w,p,unchanged=read(name)
    return dto(d,value,w,p,unchanged)


@business_whitelist(methods=['POST'])
def get_edits(work_name,page_number=1):
    n=checked(page,page_number)
    with fresh_authority():w,p=scope(work_name)
    rows=frappe.get_all(EDIT,filters={'work':w.name},fields=['name'],order_by='version desc',limit_start=(n-1)*20,limit_page_length=21);values=[]
    for row in rows[:20]:
        d,*_=read(row.name)
        values.append({k:d.get(k) for k in ('name','title','version','status','progress','cancel_requested','created_by','modified','error_code')})
    return dict(edits=values,page=n,has_more=len(rows)>20)


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def create_edit(work_name,content,request_id,base_edit=None):
    value=checked(normalize,content)
    with fresh_authority():w,p=scope(work_name,True);frozen=snapshot(w,p,value,True,True)
    actor_lock();frappe.db.sql('select name from tabCompany where name=%s for update nowait',(p.company,));w,p=read_work(w.name,True)
    with fresh_authority():scope(w.name,True);frozen=snapshot(w,p,value,True,True)
    if base_edit:
        base,*_=read(base_edit)
        if base.work!=w.name:frappe.throw('复制的视频版本必须属于当前任务。')
    key=request_key('video-edit',request_id);fingerprint=digest([w.name,value,base_edit or '']);rows=frappe.db.sql('select name,request_digest from `tabRehab Video Edit` where request_key=%s limit 1 for update nowait',(key,),as_dict=True);old=rows[0] if rows else None
    if old:
        if old.request_digest!=fingerprint:frappe.throw('同一保存请求不能更换视频内容。')
        return dict(**get_edit(old.name),reused=True)
    rows=frappe.db.sql('select version from `tabRehab Video Edit` where work=%s order by version desc limit 1 for update nowait',(w.name,));number=int(rows[0][0] if rows else 0)+1
    if number>500:frappe.throw('本任务已达到500个完整视频版本，请分期建立新运营任务。')
    d=save(frappe.get_doc(dict(doctype=EDIT,company=p.company,project=p.name,work=w.name,title=value['title'],version=number,version_key=digest([w.name,number]),base_edit=base_edit,status='Draft',created_by=frappe.session.user,content_json=canonical(value),content_digest=digest(value),source_json=canonical(frozen),source_digest=digest(frozen),request_key=key,request_digest=fingerprint,error_code='')),'create');event(d,'Created','保存不可覆盖的明确视频剪辑版本。')
    return dict(**dto(d,value,w,p,True),reused=False)


def enqueue_pending(name):
    # A committed Queued record remains visible if the broker is unavailable;
    # the regular recovery pass can enqueue that same identity later.
    try:frappe.enqueue('rehab.video_worker.run',queue=queue_name(),timeout=720,job_id='rehab-video-'+name,deduplicate=True,edit_name=name)
    except Exception:frappe.log_error(title='Rehab video enqueue unavailable',message='A retained queued edit awaits the next recovery pass.')


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def queue_export(name,expected_modified):
    d,w,p=locked(name);version(d,expected_modified)
    if d.status!='Draft':frappe.throw('只有尚未排队的视频版本可以开始导出。')
    if not render_configured():frappe.throw('视频处理队列尚未完成配置；已保存的剪辑版本保留。')
    with fresh_authority():value,_,_,unchanged=current(d,True,True,True)
    if not unchanged:frappe.throw('任务要求或素材依据已变化，请另存当前来源的新版本。')
    pending=frappe.db.sql("select name,work from `tabRehab Video Edit` where company=%s and status in ('Queued','Running') order by name limit 9 for update nowait",(d.company,),as_dict=True)
    if len(pending)>=8:frappe.throw('本机构已有8个排队或处理中的导出，请等待完成后再提交。')
    if any(row.work==d.work for row in pending):frappe.throw('本任务已有正在导出的版本，请等待完成或先取消。')
    if len(frappe.db.sql('select name from `tabRehab Discipline Asset` where work=%s limit 101 for update nowait',(w.name,)))>=100:frappe.throw('本任务已达到100份素材上限，请分期建立新任务。')
    d.update(dict(status='Queued',queued_by=frappe.session.user,queued_at=now_datetime()));save(d,'queue');event(d,'Queued','显式申请后台导出，成片仍须另建成果版本独立审核。')
    frappe.db.after_commit.add(lambda:enqueue_pending(d.name));return dto(d,value,w,p,True)


@business_whitelist(methods=['POST'])
@atomic
@controlled_write
def cancel_export(name,expected_modified=None):
    # Cancellation addresses this immutable version, never a mutable draft.
    # A progress heartbeat must not invalidate an already explicit request.
    d,w,p=locked(name)
    if d.status not in ('Draft','Queued','Running'):frappe.throw('当前视频版本已经结束。')
    if d.cancel_requested:
        value,_=validate_record(d);return dto(d,value,w,p,True)
    d.cancel_requested=1
    if d.status!='Running':d.status='Cancelled';d.finished_at=now_datetime()
    save(d,'cancel');event(d,'CancelRequested' if d.status=='Running' else 'Cancelled','当前操作者明确登记取消导出。')
    value,_=validate_record(d);return dto(d,value,w,p,True)


@business_whitelist(methods=['POST'])
def get_events(name,page_number=1):
    d,*_=read(name);n=checked(page,page_number)
    if not __import__('rehab.insurance_sources',fromlist=['own_fields']).own_fields(EVENT,{'edit','work','company','actor','event_time','action','reason'}):deny()
    rows=frappe.get_all(EVENT,filters={'edit':d.name},fields=['actor','event_time','action','reason'],order_by='creation asc,name asc',limit_start=(n-1)*30,limit_page_length=31)
    return dict(events=rows[:30],page=n,has_more=len(rows)>30)
