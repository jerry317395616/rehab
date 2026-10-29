"""Current project/native authority and bounded derivative provenance."""
from contextvars import ContextVar
from contextlib import contextmanager
from pathlib import Path
from decimal import Decimal,InvalidOperation
import hashlib,json
import frappe
from rehab.video_edit_rules import EDIT,normalize,sources
from rehab.video_edit_models import validate_record
from rehab.discipline_rules import ASSET
from rehab.discipline_sources import read_work,active,can_write,native
from rehab.assistant_sources import access_fields
from rehab.insurance_sources import own_fields
from rehab.knowledge_api import fresh_authority
from rehab.protocol_api import checked
from rehab.patient_portal_rules import text,digest

TRAIL=ContextVar('rehab_video_source_trail',default=())
BUDGET=ContextVar('rehab_video_source_budget',default=None)
GENERATED=ContextVar('rehab_generated_video_asset',default=None)
FIELDS={'name','company','project','work','title','version','base_edit','status','created_by','content_json','content_digest','source_json','source_digest','state_digest','queued_by','queued_at','started_at','finished_at','progress','cancel_requested','output_asset','output_ms','error_code','modified'}


def deny(message='当前账号没有视频版本及全部来源的读取或处理权限。'):frappe.throw(message,frappe.PermissionError)


@contextmanager
def bounded():
    token=None
    if BUDGET.get() is None:token=BUDGET.set(dict(assets=set(),bytes=0,checked=set(),derived=set(),nodes=set()))
    try:yield BUDGET.get()
    finally:
        if token is not None:BUDGET.reset(token)


def scope(work_name,write=False):
    w,p=read_work(work_name)
    state=frappe.db.get_value('User',frappe.session.user,['enabled','user_type'],as_dict=True)
    if not state or not state.enabled or state.user_type!='System User':deny()
    if not own_fields(EDIT,FIELDS):deny('当前视频字段权限不足。')
    if write:
        active(p,w)
        if not can_write(w,p):deny()
    return w,p


def path(a):
    from rehab.discipline_media import storage_path
    p=storage_path(a.storage_key);root=Path(frappe.get_site_path('private','files','rehab-discipline')).resolve()
    if p.is_symlink() or p.resolve().parent!=root or not p.is_file():frappe.throw('视频来源文件缺失或路径无效。')
    return p


def bytes_checked(a,content=True):
    budget=BUDGET.get();key=(a.name,a.sha256)
    if not content and budget is not None and key in budget['checked']:return None
    if budget is not None and key not in budget['assets']:
        budget['assets'].add(key);budget['bytes']+=int(a.byte_size or 0)
        if len(budget['assets'])>64 or budget['bytes']>384*1024*1024:frappe.throw('本次完整视频来源超过64份或384MB，须缩小范围，不能跳过来源核验。')
    data=path(a).read_bytes()
    if not data or len(data)!=a.byte_size or len(data)>25*1024*1024 or hashlib.sha256(data).hexdigest()!=a.sha256:frappe.throw('视频来源字节已经变化，请重新核对素材。')
    if budget is not None:budget['checked'].add(key)
    return data if content else None


def asset_checked(name,w,p):
    a=frappe.get_doc(ASSET,checked(text,name,'视频素材编号'));access_fields(ASSET)
    if (a.work,a.project,a.company)!=(w.name,p.name,p.company) or a.status!='Ready' or a.media_kind!='Video' or not a.no_patient_information:deny('只能选择本任务已经核对的私有视频素材。')
    derivative_guard(a);return a


def snapshot(w,p,value,verify_bytes=False,reserve=False):
    token=TRAIL.set((*TRAIL.get(),('video_pending',w.name))) if reserve else None
    try:
        with bounded() as budget:
            if reserve:budget['nodes'].add(('video_pending',w.name))
            return _snapshot(w,p,value,verify_bytes)
    finally:
        if token is not None:TRAIL.reset(token)


def _snapshot(w,p,value,verify_bytes=False):
    rows={}
    for name in sorted({c['asset'] for c in value['clips']}):
        a=asset_checked(name,w,p)
        try:
            duration=Decimal(str(a.duration))
            if not duration.is_finite() or not 0<duration<=7200:raise ValueError()
        except (InvalidOperation,ValueError,TypeError):frappe.throw('来源视频缺少有效实际时长。')
        if verify_bytes:derivative_guard(a,True);bytes_checked(a,False)
        rows[name]=dict(name=a.name,sha256=a.sha256,byte_size=a.byte_size,media_kind=a.media_kind,mime_type=a.mime_type,duration_ms=int(duration*1000),rights_basis=a.rights_basis,rights_note=a.rights_note,no_patient_information=bool(a.no_patient_information))
    checked(sources,value,rows);refs=[]
    if p.native_project:refs.append(native('Project',p.native_project,p.company))
    if w.native_task:refs.append(native('Task',w.native_task,p.company,p.native_project))
    return dict(company=p.company,project=p.name,work=w.name,work_digest=w.content_digest,assets=rows,references=refs)


def current(d,write=False,verify_bytes=False,reserve=False):
    value,frozen=validate_record(d);w,p=scope(d.work,write)
    if (d.company,d.project)!=(p.company,p.name):deny()
    # Frozen references retain their own authority even after the task is
    # reassociated; removal cannot broaden access to an earlier private copy.
    for ref in frozen.get('references',[]):native(ref['doctype'],ref['name'],d.company)
    actual=snapshot(w,p,value,verify_bytes,reserve)
    return value,w,p,digest(actual)==d.source_digest


def read(name,write=False,verify_bytes=False):
    d=frappe.get_doc(EDIT,checked(text,name,'视频版本编号'))
    with fresh_authority():
        value,w,p,unchanged=current(d,write,verify_bytes)
        return d,value,w,p,unchanged


def derivative_guard(a,verify_bytes=False):
    if not frappe.db.table_exists(EDIT):return
    columns=('company','project','work','status','derived_video_edit','derived_brand_design','sha256','byte_size','storage_key','mime_type','extension','media_kind','width','height','duration','rights_basis','rights_note','no_patient_information','file')
    rows=frappe.db.sql('select '+','.join(columns)+' from `tabRehab Discipline Asset` where name=%s lock in share mode',(a.name,),as_dict=True)
    if len(rows)!=1 or any((Decimal(str(rows[0].get(k) or 0))!=Decimal(str(a.get(k) or 0))) if k=='duration' else str(rows[0].get(k) or '')!=str(a.get(k) or '') for k in columns):frappe.throw('视频素材当前登记与所读来源不一致，请刷新核对。')
    with fresh_authority():
        w,p=read_work(a.work);access_fields(ASSET)
        if (a.company,a.project)!=(p.company,p.name) or a.status!='Ready':deny()
        with bounded() as budget:
            if a.get('derived_video_edit') and a.get('derived_brand_design'):frappe.throw('素材不能同时属于不同的生成来源。')
            _derivative_guard(a,budget,verify_bytes)
            from rehab.brand_sources import guard
            return guard(a,budget,verify_bytes)


def _derivative_guard(a,budget,verify_bytes):
    names=frappe.db.sql('select name from `tabRehab Video Edit` where output_asset=%s limit 2',(a.name,))
    parent=a.get('derived_video_edit')
    if not names and not parent:return
    if not parent or not names or names[0][0]!=parent:frappe.throw('成片与原导出版本的双向关联不一致。')
    if len(names)!=1:frappe.throw('成片处理来源不唯一，须先核对。')
    name=names[0][0];node=('video',name);trail=TRAIL.get()
    if node in trail or len(trail)>=5:frappe.throw('视频派生来源循环或超过5层，须缩小来源范围。')
    budget['nodes'].add(node)
    if len(budget['nodes'])>128:frappe.throw('视频派生版本来源超过完整核对范围，须缩小范围。')
    marker=(a.name,frappe.session.user,verify_bytes,len(trail))
    if marker in budget['derived']:return
    token=TRAIL.set((*trail,node))
    try:
        d=frappe.get_doc(EDIT,name);value,frozen=validate_record(d);w,p=scope(d.work)
        if d.status!='Ready' or d.output_asset!=a.name or (d.company,d.project,d.work)!=(a.company,a.project,a.work):deny()
        if a.sha256!=d.output_sha256 or a.byte_size!=d.output_bytes:frappe.throw('成片字节与实际导出记录不一致。')
        from rehab.video_edit_rules import CANVASES
        if (a.mime_type,a.extension,a.media_kind)!=('video/mp4','mp4','Video') or (a.width,a.height)!=CANVASES[value['canvas']] or not a.no_patient_information or (a.rights_basis,a.rights_note)!=(value['rights_basis'],value['rights_note']):frappe.throw('成片类型、画幅或权属与实际导出依据不一致。')
        # Historical work briefs do not erase earlier media. Original source
        # rights, bytes and current native permissions remain mandatory.
        for ref in frozen.get('references',[]):native(ref['doctype'],ref['name'],d.company)
        for source in frozen['assets'].values():
            original=asset_checked(source['name'],w,p)
            fields=('sha256','byte_size','media_kind','mime_type','rights_basis','rights_note')
            if any(original.get(k)!=source[k] for k in fields) or bool(original.no_patient_information)!=source['no_patient_information']:frappe.throw('成片引用的原素材依据已变化。')
            if verify_bytes:derivative_guard(original,True);bytes_checked(original,False)
        if verify_bytes:bytes_checked(a,False)
        budget['derived'].add(marker)
    finally:TRAIL.reset(token)


@contextmanager
def generated(d):
    token=GENERATED.set((d.name,d.attempt_key))
    try:yield
    finally:GENERATED.reset(token)


def validate_generated_asset(a):
    d=frappe.get_doc(EDIT,a.derived_video_edit);value,_=validate_record(d)
    if GENERATED.get()!=(d.name,d.attempt_key) or d.status!='Running' or d.cancel_requested or d.queued_by!=frappe.session.user or (d.company,d.project,d.work)!=(a.company,a.project,a.work):deny('派生成片只能由实际导出过程登记。')
    if a.status=='Ready':
        from rehab.video_edit_rules import CANVASES
        if a.storage_key!=d.reserved_output_key or (a.mime_type,a.extension,a.media_kind)!=('video/mp4','mp4','Video') or (a.width,a.height)!=CANVASES[value['canvas']] or not a.no_patient_information or (a.rights_basis,a.rights_note)!=(value['rights_basis'],value['rights_note']):frappe.throw('生成素材与已领取视频版本的编码、画幅或权属不一致。')
