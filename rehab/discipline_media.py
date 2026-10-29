"""Private operations assets, using the existing inspected media pipeline."""
from pathlib import Path
import hashlib,re
import frappe
from werkzeug.wrappers import Response
from rehab.discipline_rules import ASSET,OPERATION
from rehab.knowledge_media import inspect,store,maximum
from rehab.knowledge_rules import byte_range
from rehab.discipline_sources import read_work,can_write,active,deny
from rehab.assistant_sources import access_fields
from rehab.discipline_api import save,event,request
from rehab.protocol_api import checked,actor_lock
from rehab.screening_api import atomic
from rehab.patient_portal_rules import text
ENDPOINT='/api/method/rehab.discipline_media.media?name='

def physical_pointer(value):
    from urllib.parse import unquote,urlsplit
    import posixpath
    if not isinstance(value,str):return False
    try:path=urlsplit(value.replace('\\','/')).path
    except ValueError:return False
    for _ in range(3):path=unquote(path)
    path=posixpath.normpath('/'+path.lstrip('/'))
    return any(path==root or path.startswith(root+'/') for root in ('/private/files/rehab-discipline','/private/files/rehab-knowledge'))

class DisciplineFileMixin:
    def before_insert(self):
        # Native File ingestion can copy/normalize its URL before doc-event
        # hooks run. Check the supplied reference before reading any blob.
        file_guard(self,'before_insert')
        return super().before_insert()

def storage_path(key):
    if not isinstance(key,str) or not re.fullmatch(r'[a-f0-9]{32}\.(png|jpg|webp|pdf|mp4|webm|svg)',key):frappe.throw('运营素材存储键无效。')
    return Path(frappe.get_site_path('private','files','rehab-discipline'))/key

def asset(name,verify_bytes=False):
    a=frappe.get_doc(ASSET,checked(text,name,'运营素材编号'));w,p=read_work(a.work);access_fields(ASSET)
    if a.project!=p.name or a.company!=p.company or a.status!='Ready':deny()
    from rehab.video_edit_sources import derivative_guard
    derivative_guard(a,verify_bytes)
    return a,w,p

def dto(a):return {**{k:a.get(k) for k in ('name','title','media_kind','mime_type','byte_size','duration','width','height','rights_basis','rights_note','created_by')},'url':ENDPOINT+a.name}

@frappe.whitelist()
def get_assets(work_name):
    from rehab.video_edit_sources import bounded
    with bounded():return _get_assets(work_name)


def _get_assets(work_name):
    w,p=read_work(work_name);access_fields(ASSET)
    rows=frappe.get_all(ASSET,filters={'work':w.name,'status':'Ready'},pluck='name',order_by='creation asc',limit_page_length=101)
    if len(rows)>100:frappe.throw('素材超过在线完整范围。')
    return dict(rows=[dto(asset(n)[0]) for n in rows],can_upload=can_write(w,p) and p.status=='Active' and w.status=='Open',max_file_bytes=maximum())

@frappe.whitelist(methods=['POST'])
@atomic
def upload(work_name,rights_basis,rights_note,no_patient_information,request_id):
    actor_lock();w,p=read_work(work_name,True);active(p,w);access_fields(ASSET)
    if not can_write(w,p):deny()
    if rights_basis not in ('Original','Permission') or (no_patient_information is not True and no_patient_information!='true'):frappe.throw('须明确素材权属并核对不包含可识别患者信息。')
    rights_note=checked(text,rights_note,'素材权属依据',3000);f=frappe.request.files.get('file') if frappe.request else None
    if not f:frappe.throw('请选择素材文件。')
    title=checked(text,f.filename,'文件名',200);raw=f.stream.read(maximum()+1);key,sig,old=request('upload',request_id,[w.name,title,hashlib.sha256(raw).hexdigest(),rights_basis,rights_note],ASSET)
    if old:return dict(asset=dto(asset(old)[0]),reused=True)
    if frappe.db.count(ASSET,{'work':w.name})>=100:frappe.throw('每个任务最多保留100份素材。')
    data,values=inspect(raw,title)
    a=frappe.get_doc(dict(doctype=ASSET,company=p.company,project=p.name,work=w.name,title=title,created_by=frappe.session.user,status='Uploading',rights_basis=rights_basis,rights_note=rights_note,no_patient_information=1,request_key=key,request_digest=sig));save(a,'asset');values=store(data,values,storage=storage_path)
    try:
        from rehab.discipline_rules import operation
        with operation('asset'):
            f=frappe.get_doc(dict(doctype='File',file_name='rehab-discipline-'+a.name+'.'+values['extension'],owner='Administrator',is_private=1,file_url=ENDPOINT+a.name,file_size=values['byte_size'],attached_to_doctype=ASSET,attached_to_name=a.name,attached_to_field='file')).insert(ignore_permissions=True)
        a.reload();a.update({**values,'status':'Ready','file':f.name});save(a,'asset');event(p,'AssetUploaded','上传私有运营素材。',w);return dict(asset=dto(a),reused=False)
    except Exception:
        storage_path(values['storage_key']).unlink(missing_ok=True)
        raise

@frappe.whitelist(methods=['GET','HEAD'])
def media(name):
    a,_,_=asset(name,True);data=storage_path(a.storage_key).read_bytes()
    if len(data)!=a.byte_size or hashlib.sha256(data).hexdigest()!=a.sha256:frappe.throw('运营素材字节校验失败。')
    headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Accept-Ranges':'bytes','Vary':'Cookie, Authorization','Content-Disposition':('attachment' if a.media_kind=='Document' else 'inline')+'; filename="'+a.name+'.'+a.extension+'"'}
    if a.extension=='svg':headers['Content-Security-Policy']="sandbox; default-src 'none'; img-src data:; style-src 'none'"
    try:start,end,partial=byte_range(frappe.request.headers.get('Range'),len(data))
    except ValueError:return Response(status=416,headers={**headers,'Content-Range':f'bytes */{len(data)}'})
    if partial:headers['Content-Range']=f'bytes {start}-{end}/{len(data)}'
    r=Response(data[start:end+1] if frappe.request.method!='HEAD' else b'',status=206 if partial else 200,mimetype=a.mime_type,headers=headers);r.headers['Content-Length']=str(end-start+1);return r

def file_permission(doc,ptype=None,user=None,permission_type=None,**kwargs):
    if doc.get('attached_to_doctype')==ASSET or str(doc.get('file_url') or '').startswith(ENDPOINT) or physical_pointer(doc.get('file_url')):return False
    from rehab.knowledge_permissions import file_permission as original
    return original(doc,ptype,user,permission_type,**kwargs)

def file_query(user=None):
    from rehab.knowledge_permissions import file_query as original
    old=original(user);ours="coalesce(`tabFile`.attached_to_doctype,'')!="+frappe.db.escape(ASSET)
    return '('+old+') and ('+ours+')' if old else ours

def file_guard(doc,method=None):
    from rehab.knowledge_media import file_guard as original
    original(doc,method);old=doc.get_doc_before_save() if not doc.is_new() else None
    if physical_pointer(doc.get('file_url')) or (old and physical_pointer(old.get('file_url'))):frappe.throw('康复私有素材只能使用当前权限核验后的入口，不能另建物理文件链接。',frappe.PermissionError)
    owned=doc.get('attached_to_doctype')==ASSET or (old and old.get('attached_to_doctype')==ASSET)
    pointer=str(doc.get('file_url') or '').startswith(ENDPOINT)
    if not owned and not pointer:return
    if OPERATION.get()=='asset' and doc.is_new() and doc.get('attached_to_doctype')==ASSET and doc.is_private and doc.file_url==ENDPOINT+doc.attached_to_name:return
    frappe.throw('运营素材登记不能替换、复制、公开或删除，请保留原始证据版本。',frappe.PermissionError)
