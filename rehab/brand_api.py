"""Private immutable design versions, local previews and atomic file exports."""
from rehab.function_access import business_whitelist
import base64,hashlib,json
from functools import wraps
import frappe
from frappe.exceptions import QueryDeadlockError,QueryTimeoutError
from frappe.utils import now_datetime
from rehab.brand_rules import DESIGN,EVENT,OUTPUT,normalize,PRESETS,output_slots,image_names
from rehab.brand_models import operation,seal,validate_record,GENERATED
from rehab.brand_sources import scope,snapshot,current,read
from rehab.discipline_sources import read_work,can_write
from rehab.patient_portal_rules import canonical,digest,text,page
from rehab.protocol_api import checked,actor_lock,request_key
from rehab.knowledge_api import fresh_authority
from rehab.screening_api import atomic

def controlled(fn):
    @wraps(fn)
    def call(*args,**kwargs):
        try:return fn(*args,**kwargs)
        except (QueryDeadlockError,QueryTimeoutError):frappe.db.rollback();frappe.throw('设计或素材正在更新，本次没有保存，请刷新后重试。')
    return call

def save(d,action):
    if d.doctype==DESIGN:d.state_digest=seal(d)
    with operation(action):d.insert(ignore_permissions=True) if d.is_new() else d.save(ignore_permissions=True)
    return d

def event(d,action):return save(frappe.get_doc(dict(doctype=EVENT,design=d.name,work=d.work,company=d.company,actor=frappe.session.user,event_time=now_datetime(),action=action,content_digest=d.content_digest,state_digest=d.state_digest)),'event')

def renderer_available():
    from pathlib import Path
    from rehab.brand_render import FONT,BOLD
    return all(Path(p).is_file() for p in (FONT,BOLD)) and __import__('importlib.util',fromlist=['find_spec']).find_spec('reportlab') is not None

def dto(d,value,w,p,unchanged,outputs=None):
    from rehab.discipline_media import asset,dto as asset_dto
    if outputs is None:outputs=[dict(page=o['page'],format=o['format'],**asset_dto(asset(o['asset'])[0])) for o in validate_record(d)[2]]
    return dict(design={k:d.get(k) for k in ('name','company','project','work','title','version','base_design','created_by','status','exported_by','exported_at','modified')},content=value,source_current=unchanged,can_edit=can_write(w,p) and w.status=='Open' and p.status=='Active',can_export=d.status=='Saved' and unchanged and can_write(w,p) and w.status=='Open' and p.status=='Active',outputs=outputs,service_accepted=False)

@business_whitelist(methods=['POST'])
def get_editor(work_name):
    with fresh_authority():
        w,p=scope(work_name)
        from rehab.discipline_media import get_assets
        from rehab.knowledge_media import maximum
        assets=get_assets(w.name)
        return dict(work=dict(name=w.name,title=w.title,project=p.name,company=p.company,status=w.status),can_edit=can_write(w,p) and w.status=='Open' and p.status=='Active',assets=[a for a in assets['rows'] if a['media_kind']=='Image'],max_file_bytes=maximum(),presets=PRESETS,render_available=renderer_available(),max_pages=4,max_layers=60)

@business_whitelist(methods=['POST'])
def get_design(name):return dto(*read(name))

@business_whitelist(methods=['POST'])
def get_designs(work_name,page_number=1):
    n=checked(page,page_number)
    with fresh_authority():w,p=scope(work_name)
    rows=frappe.get_all(DESIGN,filters={'work':w.name},pluck='name',order_by='version desc',limit_start=(n-1)*20,limit_page_length=21);values=[]
    for name in rows[:20]:
        d,*_=read(name);values.append({k:d.get(k) for k in ('name','title','version','created_by','status','modified')})
    return dict(rows=values,page=n,has_more=len(rows)>20)

@business_whitelist(methods=['POST'])
@atomic
@controlled
def create_design(work_name,content,request_id,base_design=None):
    value=checked(normalize,content)
    with fresh_authority():w,p=scope(work_name,True);frozen=snapshot(w,p,value,True,True)
    actor_lock();frappe.db.sql('select name from tabCompany where name=%s for update nowait',(p.company,));w,p=read_work(w.name,True)
    with fresh_authority():scope(w.name,True);frozen=snapshot(w,p,value,True,True)
    if base_design:
        base,*_=read(base_design)
        if base.work!=w.name:frappe.throw('复制来源必须是当前任务的设计。')
    key=request_key('brand-design',request_id);sig=digest([w.name,value,base_design or '']);old=frappe.db.sql('select name,request_digest from `tabRehab Brand Design` where request_key=%s limit 1 for update nowait',(key,),as_dict=True)
    if old:
        if old[0].request_digest!=sig:frappe.throw('同一保存请求不能更换设计内容。')
        return dict(**get_design(old[0].name),reused=True)
    previous=frappe.db.sql('select version from `tabRehab Brand Design` where work=%s order by version desc limit 1 for update nowait',(w.name,));number=int(previous[0][0] if previous else 0)+1
    if number>500:frappe.throw('本任务已有500版设计，请分期建立新运营任务。')
    d=save(frappe.get_doc(dict(doctype=DESIGN,company=p.company,project=p.name,work=w.name,title=value['title'],version=number,version_key=digest([w.name,number]),base_design=base_design,status='Saved',created_by=frappe.session.user,content_json=canonical(value),content_digest=digest(value),source_json=canonical(frozen),source_digest=digest(frozen),outputs_json='[]',output_digest=digest([]),request_key=key,request_digest=sig,storage_seed=__import__('uuid').uuid4().hex)),'create');event(d,'Created');return dict(**dto(d,value,w,p,True),reused=False)

def inputs_for(frozen):
    from rehab.video_edit_sources import bytes_checked
    from rehab.discipline_rules import ASSET
    return {name:dict(data=bytes_checked(frappe.get_doc(ASSET,name)),sha256=row['sha256']) for name,row in frozen['assets'].items()}

@business_whitelist(methods=['POST'])
def preview(work_name,content,page_id):
    value=checked(normalize,content,False)
    with fresh_authority():w,p=scope(work_name);frozen=snapshot(w,p,value,True);inputs=inputs_for(frozen)
    selected=next((p for p in value['pages'] if p['id']==page_id),None)
    if not selected:frappe.throw('请选择当前设计画板。')
    # A real local proof, never a cached or externally generated image.
    from rehab.brand_render import page_render,prepare_inputs,BrandRenderError
    from PIL import Image
    from io import BytesIO
    try:image,_,_=page_render(selected,value,prepare_inputs(inputs),__import__('time').monotonic()+30)
    except BrandRenderError as e:frappe.throw(str(e))
    try:
        image.thumbnail((1280,1280),Image.Resampling.LANCZOS);out=BytesIO();image.save(out,format='PNG');encoded=base64.b64encode(out.getvalue()).decode('ascii')
    finally:image.close()
    with fresh_authority():w,p=scope(work_name);actual=snapshot(w,p,value,True)
    if digest(actual)!=digest(frozen):frappe.throw('预览期间任务或图片已经变化，请重新核对。')
    return dict(image='data:image/png;base64,'+encoded,page=selected['id'],content_digest=digest(value))

@business_whitelist(methods=['POST'])
@atomic
@controlled
def export_design(name):
    with fresh_authority():
        initial,value,w,p,unchanged=read(name,True,True,True);frozen=json.loads(initial.source_json);inputs=inputs_for(frozen)
    if initial.status=='Exported':return dict(**dto(initial,value,w,p,unchanged),reused=True)
    if not unchanged:frappe.throw('任务要求或图片依据已变化，请核对后另存设计版本。')
    if not renderer_available():frappe.throw('品牌导出工具或中文字体尚未就绪，已保存的设计仍保留。')
    # Work/company locks serialize insertion. Shared current reads do not
    # block our final independent source/authority check.
    from rehab.knowledge_media import maximum,inspect,store
    from rehab.brand_render import render,BrandRenderError
    try:rendered=render(value,inputs,maximum())
    except BrandRenderError as e:frappe.throw(str(e))
    # Render outside the shared company/work write locks. Original authority,
    # source bytes and the immutable version are checked again before publish.
    actor_lock();frappe.db.sql('select name from tabCompany where name=%s for update nowait',(initial.company,));w,p=read_work(initial.work,True);d=frappe.get_doc(DESIGN,initial.name,for_update=True)
    with fresh_authority():value,_,_,unchanged=current(d,True,True,True)
    if d.status=='Exported':return dict(**dto(d,value,w,p,unchanged),reused=True)
    if not unchanged or (initial.content_digest,initial.source_digest)!=(d.content_digest,d.source_digest):frappe.throw('排版期间设计或原始依据已变化，本次没有登记成品。')
    count=frappe.db.sql('select name from `tabRehab Discipline Asset` where work=%s limit 101 lock in share mode',(w.name,))
    if len(count)+len(output_slots(value))>100:frappe.throw('本次全部导出将超过100份任务素材，请分期建立新任务。')
    from rehab.brand_recovery import keys,discard_unregistered
    if discard_unregistered(d):event(d,'Recovered')
    reserved=list(keys(d));written=[]
    from rehab.discipline_rules import ASSET,operation as asset_operation
    from rehab.discipline_api import save as asset_save,event as discipline_event
    from rehab.discipline_media import storage_path,ENDPOINT,dto as asset_dto
    expected={};token=GENERATED.set((d.name,frappe.session.user,expected));outputs=[];views=[]
    try:
        for index,row in enumerate(rendered):
            title=value['title']+' — '+(next(p['name'] for p in value['pages'] if p['id']==row['page']) if row['page'] else '全部画板')+'.'+row['extension']
            a=frappe.get_doc(dict(doctype=ASSET,company=p.company,project=p.name,work=w.name,title=title[:140],created_by=frappe.session.user,status='Uploading',rights_basis=value['rights_basis'],rights_note=value['rights_note'],no_patient_information=1,request_key=digest(['brand-output',d.name,index]),request_digest=digest([d.content_digest,d.source_digest,index]),derived_brand_design=d.name));asset_save(a,'asset')
            # Generated PNG already contains only our clean canvas and its
            # explicit print dpi. Generic upload cleaning would erase that dpi.
            if row['extension'] in ('svg','png'):data=row['data'];values={k:row[k] for k in ('extension','mime_type','media_kind','width','height')};values['duration']=0
            else:
                data,values=inspect(row['data'],'brand.'+row['extension']);values.update(width=row['width'],height=row['height'],duration=0)
            values=store(data,values,storage=lambda ignored:storage_path(reserved[index]));written.append(storage_path(values['storage_key']));expected[a.name]=dict(values)
            with asset_operation('asset'):
                f=frappe.get_doc(dict(doctype='File',file_name='rehab-discipline-'+a.name+'.'+values['extension'],owner='Administrator',is_private=1,file_url=ENDPOINT+a.name,file_size=values['byte_size'],attached_to_doctype=ASSET,attached_to_name=a.name,attached_to_field='file')).insert(ignore_permissions=True)
            a.reload();a.update({**values,'status':'Ready','file':f.name});asset_save(a,'asset');o=dict(page=row['page'],format=row['format'],asset=a.name,sha256=a.sha256,byte_size=a.byte_size);outputs.append(o);views.append(dict(page=row['page'],format=row['format'],**asset_dto(a)))
            save(frappe.get_doc(dict(doctype=OUTPUT,design=d.name,asset=a.name,company=p.company,work=w.name,page=row['page'],format=row['format'],sha256=a.sha256,byte_size=a.byte_size,output_key=digest([d.name,row['page'],row['format']]))),'output')
        with fresh_authority():_,_,_,unchanged=current(d,True,True,True)
        if not unchanged:frappe.throw('导出期间任务或图片依据已变化，本次生成文件已回滚。')
        d.update(dict(status='Exported',exported_by=frappe.session.user,exported_at=now_datetime(),outputs_json=canonical(outputs),output_digest=digest(outputs)));save(d,'export');event(d,'Exported');discipline_event(p,'BrandExported','品牌设计已实际导出为私有素材，须另建成果版本独立审核。',w)
        return dict(**dto(d,value,w,p,True,views),reused=False)
    except Exception:
        for path in written:path.unlink(missing_ok=True)
        raise
    finally:GENERATED.reset(token)

@business_whitelist(methods=['POST'])
def get_events(name,page_number=1):
    d,*_=read(name);n=checked(page,page_number)
    if not __import__('rehab.insurance_sources',fromlist=['own_fields']).own_fields(EVENT,{'design','work','company','actor','event_time','action'}):frappe.throw('当前账号没有设计事件字段权限。',frappe.PermissionError)
    rows=frappe.get_all(EVENT,filters={'design':d.name},fields=['actor','event_time','action'],order_by='creation asc,name asc',limit_start=(n-1)*30,limit_page_length=31);return dict(rows=rows[:30],page=n,has_more=len(rows)>30)
