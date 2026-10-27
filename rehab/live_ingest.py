"""Authenticated ordered MPEG-TS uploads; bytes never enter the public files tree."""
from pathlib import Path
from datetime import timedelta
import hashlib
import json
import os
import re
import subprocess
import uuid
import frappe
from frappe.utils import now_datetime, get_datetime, today
from rehab.live_rules import COURSE, SEGMENT, MAX_SEGMENTS, MAX_BYTES, SEGMENT_BYTES, integer, probe_values
from rehab.live_sources import read, editor
from rehab.live_api import save, event
from rehab.assistant_sources import access_fields
from rehab.discipline_sources import deny
from rehab.protocol_api import actor_lock, checked
from rehab.screening_api import atomic


def storage_path(key):
    if not isinstance(key, str) or not re.fullmatch(r'[a-f0-9]{32}\.ts', key):
        frappe.throw('直播分片存储标识无效。')
    private = Path(frappe.get_site_path('private', 'files')).resolve()
    root = (private / 'rehab-live').resolve()
    target = (root / key).resolve()
    if not root.is_relative_to(private) or target.parent != root:
        frappe.throw('直播分片路径无效。')
    return target


def verify_recording(course):
    access_fields(SEGMENT)
    rows=frappe.get_all(SEGMENT, filters={'course':course.name},
        fields=['sequence','byte_size','duration','storage_key'],order_by='sequence asc',limit_page_length=MAX_SEGMENTS+1)
    if not rows or len(rows)!=course.segment_count or len(rows)>MAX_SEGMENTS:
        frappe.throw('录像分片数量不完整。')
    if any(row.sequence!=i or not storage_path(row.storage_key).is_file() or storage_path(row.storage_key).stat().st_size!=row.byte_size for i,row in enumerate(rows)):
        frappe.throw('录像分片序号或实际文件不完整。')
    if sum(r.byte_size for r in rows)!=course.total_bytes or abs(sum(r.duration for r in rows)-course.total_duration)>0.01:
        frappe.throw('录像累计大小或时长与实际分片不一致。')


@frappe.whitelist()
def get_ingest(name):
    course, project = read(name)
    access_fields(SEGMENT)
    if not editor(course, project):
        deny()
    previous=frappe.db.get_value(SEGMENT,{'course':course.name,'sequence':course.segment_count-1},'sha256') if course.segment_count else None
    return dict(course=course.name, status=course.status, next_sequence=course.segment_count or 0,last_sha256=previous,
        segment_max_bytes=SEGMENT_BYTES, total_max_bytes=MAX_BYTES,
        endpoint='/api/method/rehab.live_ingest.upload_segment',
        auth='native_Frappe_API_token_of_current_enabled_team_operator',
        server_time=str(now_datetime()))


@frappe.whitelist(methods=['POST'])
@atomic
def upload_segment(name, sequence, discontinuity='false'):
    actor_lock()
    course, project = read(name, True)
    access_fields(SEGMENT)
    if course.status != 'Live' or project.status != 'Active' or not editor(course, project):
        deny()
    if str(course.review_due_on) < today() or now_datetime() > get_datetime(course.ends_at)+timedelta(minutes=30):
        frappe.throw('直播接收时段已结束。')
    sequence = checked(integer, sequence, '分片序号', 0, MAX_SEGMENTS-1)
    if discontinuity not in (True, False, 'true', 'false') or type(discontinuity) not in (str, bool):
        frappe.throw('分片连续性标记无效。')
    discontinuity = discontinuity is True or discontinuity == 'true'
    file = frappe.request.files.get('file') if frappe.request else None
    if not file:
        frappe.throw('缺少实际视频分片。')
    data = file.stream.read(SEGMENT_BYTES+1)
    if not data or len(data)>SEGMENT_BYTES or len(data)%188 or any(data[n]!=0x47 for n in range(0,len(data),188)):
        frappe.throw('分片为空、超限或不是有效的 MPEG-TS 数据包。')
    sha = hashlib.sha256(data).hexdigest()
    old = frappe.db.get_value(SEGMENT, {'course':course.name, 'sequence':sequence},
        ['name','sha256','discontinuity'], as_dict=True)
    if old:
        if old.sha256 != sha or bool(old.discontinuity) != discontinuity:
            frappe.throw('已接收分片不可覆盖；重试须使用相同字节和连续性标记。')
        return dict(name=old.name, sequence=sequence, reused=True, next_sequence=course.segment_count)
    if sequence != (course.segment_count or 0):
        frappe.throw('分片必须按接收端返回的连续序号上传，不能跳号。')
    if (course.total_bytes or 0)+len(data)>MAX_BYTES:
        frappe.throw('课程视频字节已达到25GiB上限。')
    path = storage_path(uuid.uuid4().hex+'.ts')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    path.chmod(0o600)
    frappe.db.after_rollback.add(lambda:path.unlink(missing_ok=True))
    try:
        result = subprocess.run(['/usr/bin/ffprobe','-v','error','-protocol_whitelist','file,pipe',
            '-show_entries','format=format_name,duration:stream=codec_type,codec_name,width,height',
            '-of','json',str(path)], capture_output=True, check=True, text=True, timeout=15)
        values = checked(probe_values, json.loads(result.stdout))
        if (course.total_duration or 0)+values['duration']>12*3600:
            frappe.throw('单场直播累计视频时长不得超过12小时。')
        if sequence:
            previous=frappe.db.get_value(SEGMENT, {'course':course.name,'sequence':sequence-1}, ['width','height'], as_dict=True)
            if not previous or ((previous.width,previous.height)!=(values['width'],values['height']) and not discontinuity):
                frappe.throw('画面尺寸变化须明确标记新的不连续分片。')
        segment=save(frappe.get_doc(dict(doctype=SEGMENT, company=course.company, course=course.name,
            sequence=sequence, sequence_key=hashlib.sha256((course.name+':'+str(sequence)).encode()).hexdigest(),
            sha256=sha, byte_size=len(data), storage_key=path.name, duration=values['duration'],
            width=values['width'], height=values['height'], discontinuity=int(discontinuity),
            discontinuity_before=course.discontinuities or 0, uploaded_by=frappe.session.user,
            received_at=now_datetime())), 'ingest')
        course.segment_count=sequence+1
        course.total_bytes=(course.total_bytes or 0)+len(data)
        course.total_duration=(course.total_duration or 0)+values['duration']
        course.discontinuities=(course.discontinuities or 0)+int(discontinuity)
        course.last_segment_at=now_datetime()
        save(course,'ingest')
        if sequence==0:
            event(course,'FirstSignal','接收到首个实际视频分片。')
        return dict(name=segment.name, sequence=sequence, reused=False, next_sequence=sequence+1)
    except (subprocess.SubprocessError, OSError, ValueError, KeyError):
        path.unlink(missing_ok=True)
        frappe.throw('视频分片无法通过本地格式检查。')
    except Exception:
        path.unlink(missing_ok=True)
        raise
