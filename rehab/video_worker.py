"""A dedicated site queue renders once; expired claims never auto-render again."""
from datetime import timedelta
from pathlib import Path
from contextlib import contextmanager
import json,os,re,shutil,time,uuid
import frappe
from frappe.utils import now_datetime,get_datetime
from rehab.video_edit_rules import EDIT,EVENT
from rehab.video_edit_models import validate_record
from rehab.video_edit_api import save,event,queue_name,enqueue_pending
from rehab.video_edit_sources import read,current,scope,snapshot,asset_checked,bytes_checked
from rehab.knowledge_api import fresh_authority
from rehab.video_pipeline import render,RenderError,RenderCancelled
from rehab.patient_portal_rules import digest


def temporary_root():
    private=Path(frappe.get_site_path('private')).resolve();root=private/'rehab-video-jobs'
    if root.is_symlink() or root.resolve().parent!=private:raise RenderError('invalid_local_path')
    root.mkdir(mode=0o700,parents=True,exist_ok=True);root.chmod(0o700);return root


def claim(name):
    d=frappe.get_doc(EDIT,name,for_update=True);validate_record(d)
    if d.status!='Queued':frappe.db.rollback();return None
    d.update(dict(status='Running',started_at=now_datetime(),attempt_key=uuid.uuid4().hex,reserved_output_key=uuid.uuid4().hex+'.mp4',lease_until=now_datetime()+timedelta(seconds=90)))
    save(d,'claim');event(d,'Started','专用后台进程已实际领取一次视频导出。');frappe.db.commit();return d


def temporary_path(d):
    if not isinstance(d.attempt_key,str) or not re.fullmatch('[a-f0-9]{32}',d.attempt_key):raise RenderError('invalid_local_path')
    parent=temporary_root();path=parent/('render-'+d.attempt_key)
    if path.is_symlink() or path.resolve().parent!=parent.resolve():raise RenderError('invalid_local_path')
    return path


def discard_temporary(d):
    path=temporary_path(d)
    if path.exists():shutil.rmtree(path)


@contextmanager
def workspace(d):
    root=temporary_path(d);root.mkdir(mode=0o700)
    try:yield root
    finally:discard_temporary(d)


def discard_reserved(d):
    if not d.reserved_output_key:return
    from rehab.discipline_media import storage_path
    # One sealed reservation key belongs to one attempt. Never remove media
    # that has a committed native asset registration.
    if frappe.db.sql('select name from `tabRehab Discipline Asset` where storage_key=%s limit 1 for update',(d.reserved_output_key,)):return
    path=storage_path(d.reserved_output_key);root=Path(frappe.get_site_path('private','files','rehab-discipline')).resolve()
    if path.is_symlink() or path.resolve().parent!=root:raise RenderError('invalid_local_path')
    path.unlink(missing_ok=True)


def finish(name,token,state,error=''):
    frappe.db.rollback();frappe.set_user('Administrator');d=frappe.get_doc(EDIT,name,for_update=True);validate_record(d)
    if d.status!='Running' or d.attempt_key!=token:frappe.db.rollback();return
    if d.cancel_requested:state='Cancelled';error=''
    if state=='Cancelled' and not d.cancel_requested:state='Failed';error='Interrupted'
    d.update(dict(status=state,error_code=error,finished_at=now_datetime(),lease_until=None));save(d,'finish');event(d,state,'视频导出已取消。' if state=='Cancelled' else '导出未完成，原版本和素材均保留；可明确建立新版本后重新导出。');discard_reserved(d);discard_temporary(d);frappe.db.commit()


def publish(name,token,output,info):
    frappe.db.rollback();initial=frappe.get_doc(EDIT,name);frappe.set_user(initial.queued_by)
    from rehab.protocol_api import actor_lock
    from rehab.discipline_sources import read_work
    from rehab.discipline_api import save as asset_save,event as discipline_event
    from rehab.discipline_rules import ASSET,operation
    from rehab.knowledge_media import maximum,inspect,store
    from rehab.discipline_media import storage_path,ENDPOINT
    actor_lock();frappe.db.sql('select name from tabCompany where name=%s for update nowait',(initial.company,));w,p=read_work(initial.work,True);d=frappe.get_doc(EDIT,name,for_update=True)
    if d.status!='Running' or d.attempt_key!=token:raise RenderError('claim_ended')
    if d.cancel_requested:raise RenderCancelled('requested')
    if not d.lease_until or get_datetime(d.lease_until)<now_datetime():raise RenderError('interrupted')
    with fresh_authority():value,_,_,unchanged=current(d,True,True,True)
    if not unchanged:raise RenderError('source_changed')
    # The work/company locks already serialize every asset insertion. A
    # current shared capacity read preserves the source rows for the final
    # independent authority check without self-blocking that new connection.
    if len(frappe.db.sql('select name from `tabRehab Discipline Asset` where work=%s limit 101 lock in share mode',(w.name,)))>=100:raise RenderError('asset_capacity')
    raw=Path(output).read_bytes()
    if len(raw)>maximum():raise RenderError('output_too_large')
    data,values=inspect(raw,'render.mp4')
    a=frappe.get_doc(dict(doctype=ASSET,company=p.company,project=p.name,work=w.name,title=value['title']+'.mp4',created_by=frappe.session.user,status='Uploading',rights_basis=value['rights_basis'],rights_note=value['rights_note'],no_patient_information=1,request_key=digest(['video-render-asset',d.name]),request_digest=digest([d.content_digest,d.source_digest,d.attempt_key]),derived_video_edit=d.name))
    from rehab.video_edit_sources import generated
    with generated(d):
        asset_save(a,'asset');values=store(data,values,storage=lambda ignored:storage_path(d.reserved_output_key))
        with operation('asset'):
            f=frappe.get_doc(dict(doctype='File',file_name='rehab-discipline-'+a.name+'.mp4',owner='Administrator',is_private=1,file_url=ENDPOINT+a.name,file_size=values['byte_size'],attached_to_doctype=ASSET,attached_to_name=a.name,attached_to_field='file')).insert(ignore_permissions=True)
        a.reload();a.update({**values,'status':'Ready','file':f.name});asset_save(a,'asset')
    if get_datetime(d.lease_until)<now_datetime():raise RenderError('interrupted')
    with fresh_authority():_,_,_,unchanged=current(d,True,True,True)
    if not unchanged:raise RenderError('source_changed')
    # File, asset and completion are one transaction. The reserved path was
    # committed at claim time so an interrupted final write remains recoverable.
    d.update(dict(status='Ready',progress=1000,output_asset=a.name,output_ms=info['duration_ms'],output_sha256=values['sha256'],output_bytes=values['byte_size'],finished_at=now_datetime(),lease_until=None,error_code=''));save(d,'finish');event(d,'Ready','实际成片已通过字节、编码、画幅和时长检查；尚未进行成果独立审核。');discipline_event(p,'VideoRendered','视频剪辑已导出为本任务私有素材，须另建成果版本独立审核。',w);frappe.db.commit()


def run(edit_name):
    # This entry is deliberately not whitelisted. RQ invokes it from the exact
    # site queue; the requested actor is read from the sealed database record.
    previous=frappe.session.user;frappe.set_user('Administrator');d=claim(edit_name)
    if not d:frappe.set_user(previous);return
    token=d.attempt_key;last_pulse=0;last_authority=0;latest=0
    try:
        frappe.set_user(d.queued_by)
        with fresh_authority():value,w,p,unchanged=current(d,True,True,True)
        if not unchanged:raise RenderError('source_changed')
        from rehab.knowledge_media import maximum
        limit=maximum()
        def progress(at):
            nonlocal latest
            latest=max(latest,min(999,int(at)))
        def check():
            nonlocal last_pulse,last_authority
            clock=time.monotonic()
            if clock-last_pulse<1:return
            frappe.db.rollback();frappe.set_user('Administrator');row=frappe.get_doc(EDIT,d.name,for_update=True);validate_record(row)
            if row.status!='Running' or row.attempt_key!=token:frappe.db.rollback();raise RenderError('claim_ended')
            if row.cancel_requested:frappe.db.rollback();raise RenderCancelled('requested')
            if not row.lease_until or get_datetime(row.lease_until)<now_datetime():frappe.db.rollback();raise RenderError('interrupted')
            row.progress=max(int(row.progress or 0),latest);row.lease_until=now_datetime()+timedelta(seconds=90);save(row,'progress');frappe.db.commit();last_pulse=clock
            if clock-last_authority>=5:
                frappe.set_user(d.queued_by)
                with fresh_authority():_,_,_,unchanged=current(row,True)
                if not unchanged:raise RenderError('source_changed')
                last_authority=clock
            frappe.set_user(d.queued_by)
        with workspace(d) as root:
            root.chmod(0o700);inputs={}
            for i,name in enumerate(sorted({c['asset'] for c in value['clips']})):
                check()
                with fresh_authority():w,p=scope(d.work,True);a=asset_checked(name,w,p);raw=bytes_checked(a)
                source=root/f'source-{i:02}.{a.extension}'
                with source.open('xb') as f:f.write(raw)
                source.chmod(0o600);inputs[name]=dict(path=source,sha256=a.sha256)
            output,info=render(value,inputs,root,limit,progress,check);publish(d.name,token,output,info)
    except RenderCancelled:finish(d.name,token,'Cancelled')
    except frappe.PermissionError:finish(d.name,token,'Failed','AccessChanged')
    except RenderError as error:
        codes={'source_changed':'SourceChanged','output_too_large':'OutputTooLarge','render_timeout':'Timeout','font_unavailable':'Unavailable','asset_capacity':'Unavailable','interrupted':'Interrupted','claim_ended':'Interrupted'}
        finish(d.name,token,'Failed',codes.get(str(error),'EncoderFailed'))
    except Exception as error:
        # Keep diagnostics actionable without logging authored text, source
        # identifiers, SQL values or exception messages.
        import traceback
        frames=[dict(file=Path(f.filename).name,line=f.lineno,function=f.name) for f in traceback.extract_tb(error.__traceback__)]
        frappe.logger('rehab_video').error(json.dumps(dict(error=type(error).__name__,frames=frames)))
        finish(d.name,token,'Failed','EncoderFailed')
    finally:frappe.db.rollback();frappe.set_user(previous)


def tick():
    if frappe.session.user!='Administrator':frappe.throw('仅系统后台可恢复视频处理队列。',frappe.PermissionError)
    if not frappe.db.table_exists(EDIT):return dict(queued=0,recovered=0)
    rows=frappe.db.sql("select name from `tabRehab Video Edit` where status='Running' and lease_until<%s order by lease_until limit 50 for update nowait",(now_datetime(),),as_dict=True);recovered=0
    for row in rows:
        d=frappe.get_doc(EDIT,row.name,for_update=True);validate_record(d)
        if d.status!='Running' or not d.lease_until or get_datetime(d.lease_until)>=now_datetime():continue
        d.update(dict(status='Cancelled' if d.cancel_requested else 'Failed',error_code='' if d.cancel_requested else 'Interrupted',finished_at=now_datetime(),lease_until=None));save(d,'recover');event(d,'Recovered','真实处理依据已超时，保留中断结果；不会自动重做或生成成片。');discard_reserved(d);discard_temporary(d);recovered+=1
    frappe.db.commit()
    queued=frappe.get_all(EDIT,filters={'status':'Queued'},pluck='name',order_by='queued_at',limit_page_length=50)
    for name in queued:enqueue_pending(name)
    return dict(queued=len(queued),recovered=recovered)
