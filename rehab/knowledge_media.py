"""Private bytes in the native backup tree, served only by the scoped endpoint.

Native File holds a private, guarded API pointer, never the physical byte URL.
Copying File metadata therefore cannot turn a private draft into public bytes.
"""
from io import BytesIO
from pathlib import Path
import hashlib
import json
import math
import subprocess
import uuid
import frappe
from rehab.knowledge_rules import MEDIA, MIME, operation

ENDPOINT='/api/method/rehab.knowledge_api.media?name='


def maximum():
    from frappe.utils.file_manager import get_max_file_size
    return min(int(get_max_file_size()),25*1024*1024)


def storage_path(key):
    if not isinstance(key,str) or not __import__('re').fullmatch(r'[a-f0-9]{32}\.(png|jpg|webp|mp4|webm|pdf)',key):
        frappe.throw('素材存储标识无效。')
    private=Path(frappe.get_site_path('private','files')).resolve()
    root=(private/'rehab-knowledge').resolve()
    target=(root/key).resolve()
    if not root.is_relative_to(private) or target.parent!=root:
        frappe.throw('素材路径无效。')
    return target


def inspect(data,filename):
    if not isinstance(data,bytes) or not data or len(data)>maximum():
        frappe.throw('素材为空或超过当前站点允许的大小。')
    extension=Path(filename).suffix.lower().lstrip('.')
    if extension=='jpeg':extension='jpg'
    if extension not in MIME:
        frappe.throw('支持 PNG、JPEG、WebP、MP4、WebM 和 PDF。')
    values={'extension':extension,'mime_type':MIME[extension],'width':0,'height':0,'duration':0}
    if extension in ('png','jpg','webp'):
        from PIL import Image, ImageOps
        try:
            with Image.open(BytesIO(data)) as image:
                expected={'png':'PNG','jpg':'JPEG','webp':'WEBP'}[extension]
                if image.format!=expected or image.width>4096 or image.height>4096 or image.width*image.height>16000000 or getattr(image,'n_frames',1)!=1:
                    raise ValueError()
                image.verify()
            with Image.open(BytesIO(data)) as image:
                image=ImageOps.exif_transpose(image)
                image=image.convert('RGB' if extension=='jpg' else 'RGBA')
                image.info.clear()
                out=BytesIO();image.save(out,format=expected,**({'quality':92} if extension in ('jpg','webp') else {}));data=out.getvalue()
                values.update(width=image.width,height=image.height)
        except Exception:
            frappe.throw('图片格式、尺寸或压缩数据无效；仅支持静态图片。')
        values['media_kind']='Image'
    elif extension=='pdf':
        if not data.startswith(b'%PDF-') or b'%%EOF' not in data[-2048:]:
            frappe.throw('PDF 文件头或结尾无效。')
        values['media_kind']='Document'
    else:
        if (extension=='mp4' and not (len(data)>=12 and data[4:8]==b'ftyp')) or (extension=='webm' and not data.startswith(b'\x1aE\xdf\xa3')):
            frappe.throw('视频类型与文件内容不符。')
        values['media_kind']='Video'
    if len(data)>maximum():
        frappe.throw('处理后的素材超过站点允许大小。')
    return data,values


def store(data,values,storage=None):
    path=(storage or storage_path)(uuid.uuid4().hex+'.'+values['extension']);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb') as out:
        out.write(data);out.flush();__import__('os').fsync(out.fileno())
    path.chmod(0o600)
    # New bytes disappear on rollback. Published bytes are never overwritten.
    frappe.db.after_rollback.add(lambda:path.unlink(missing_ok=True))
    if values['media_kind']=='Video':
        try:
            command=['/usr/bin/ffprobe','-v','error','-protocol_whitelist','file,pipe','-show_entries','format=format_name,duration:stream=codec_type,codec_name,width,height','-of','json',str(path)]
            result=subprocess.run(command,check=True,capture_output=True,text=True,timeout=20)
            info=json.loads(result.stdout);videos=[s for s in info.get('streams',[]) if s.get('codec_type')=='video']
            duration=float(info['format']['duration'])
            if len(videos)!=1 or not math.isfinite(duration) or not 0<duration<=7200:
                raise ValueError()
            video=videos[0]
            allowed=('h264',) if values['extension']=='mp4' else ('vp8','vp9','av1')
            if video.get('codec_name') not in allowed or not 0<video.get('width',0)<=3840 or not 0<video.get('height',0)<=2160:
                raise ValueError()
            values.update(duration=duration,width=video['width'],height=video['height'])
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):
            path.unlink(missing_ok=True)
            frappe.throw('视频无法校验；MP4 须为 H.264，WebM 须为 VP8/VP9/AV1，最长 2 小时且不超过 4K。')
    values.update(storage_key=path.name,sha256=hashlib.sha256(data).hexdigest(),byte_size=len(data))
    return values


def file_guard(doc,method=None):
    """Only our File metadata is constrained; other apps keep native behavior."""
    old=doc.get_doc_before_save() if not doc.is_new() else None
    owned=doc.get('attached_to_doctype')==MEDIA or (old and old.get('attached_to_doctype')==MEDIA)
    pointer=str(doc.get('file_url') or '').startswith(ENDPOINT)
    if not owned and not pointer:
        return
    if operation()=='upload' and doc.is_new() and doc.get('attached_to_doctype')==MEDIA and doc.is_private and doc.file_url==ENDPOINT+doc.attached_to_name:
        return
    frappe.throw('知识素材登记不可额外复制、替换、公开或删除；使用知识库版本及撤回流程。',frappe.PermissionError)
