"""Minimal course catalogue and revocable same-origin HLS, no public DocPerms."""
import hashlib
import frappe
from frappe.utils import today, now_datetime, get_datetime, get_system_timezone
from werkzeug.wrappers import Response
from rehab.live_rules import COURSE, GRANT, SEGMENT, MAX_SEGMENTS, MAX_WINDOW, live_window, manifest, page
from rehab.live_sources import watch, parsed
from rehab.live_ingest import storage_path
from rehab.knowledge_rules import byte_range
from rehab.protocol_api import checked
from rehab.patient_portal_rules import text

HEADERS={'Cache-Control':'private, no-store','Pragma':'no-cache','X-Content-Type-Options':'nosniff',
         'Vary':'Cookie, Authorization','Cross-Origin-Resource-Policy':'same-origin'}


def dto(course):
    value=parsed(course)
    return dict(name=course.name,title=value['title'],presenter=value['presenter'],summary=value['summary'],
        starts_at=value['starts_at'],ends_at=value['ends_at'],audience=course.audience,status=course.status,
        replay_available=bool(course.status=='Ended' and course.replay_reviewed_by and course.replay_reviewed_at),
        signal_available=bool(course.status=='Live' and course.last_segment_at and (now_datetime()-get_datetime(course.last_segment_at)).total_seconds()<=45),
        timezone=get_system_timezone(),
        playlist_url='/api/method/rehab.live_public.playlist?name='+course.name)


@frappe.whitelist(allow_guest=True, methods=['GET'])
def catalog(page_number=1):
    number=checked(page,page_number)
    user=frappe.session.user
    enabled=user!='Guest' and frappe.db.get_value('User',user,'enabled')
    rows=frappe.db.sql(f"""select c.name from `tab{COURSE}` c
        where c.status in ('Approved','Live','Ended') and c.reviewed_by is not null
        and c.reviewed_at is not null and c.review_due_on>=%s
        and exists (select p.name from `tabRehab Discipline Project` p where p.name=c.project
            and p.company=c.company and p.status in ('Active','Closed'))
        and (c.audience='Public' or (%s=1 and c.audience='Whitelist' and exists
            (select g.name from `tab{GRANT}` g where g.course=c.name and g.user=%s
             and g.status='Active' and g.valid_until>=%s)))
        order by c.starts_at desc,c.name desc limit %s offset %s""",
        (today(),int(bool(enabled)),user,today(),21,(number-1)*20),as_dict=True)
    return dict(rows=[dto(watch(r.name)) for r in rows[:20]],page=number,has_more=len(rows)>20)


@frappe.whitelist(allow_guest=True, methods=['GET'])
def course(name):
    return dto(watch(name))


@frappe.whitelist(allow_guest=True, methods=['GET','HEAD'])
def playlist(name):
    course=watch(name,True)
    live=course.status=='Live'
    rows=frappe.get_all(SEGMENT,filters={'course':course.name},
        fields=['name','sequence','duration','discontinuity','discontinuity_before'],
        order_by='sequence desc' if live else 'sequence asc',limit_page_length=MAX_WINDOW if live else MAX_SEGMENTS+1)
    if len(rows)>MAX_SEGMENTS:
        frappe.throw('课程分片超过完整播放范围。')
    if live:
        rows=live_window(rows)
    data=checked(manifest,rows,not live).encode()
    response=Response(data if frappe.request.method!='HEAD' else b'',mimetype='application/vnd.apple.mpegurl',headers=HEADERS)
    response.headers['Content-Length']=str(len(data))
    return response


@frappe.whitelist(allow_guest=True, methods=['GET','HEAD'])
def segment(name):
    name=checked(text,name,'视频分片编号')
    row=frappe.get_doc(SEGMENT,name)
    course=watch(row.course,True)
    if row.company!=course.company or (course.status=='Live' and row.sequence<max(0,course.segment_count-MAX_WINDOW-32)):
        frappe.throw('该分片不在当前可播放范围内。',frappe.PermissionError)
    data=storage_path(row.storage_key).read_bytes()
    if len(data)!=row.byte_size or hashlib.sha256(data).hexdigest()!=row.sha256:
        frappe.throw('直播分片字节校验失败。')
    headers={**HEADERS,'Accept-Ranges':'bytes','Content-Disposition':'inline; filename="'+row.name+'.ts"'}
    try:
        start,end,partial=byte_range(frappe.request.headers.get('Range'),len(data))
    except ValueError:
        return Response(status=416,headers={**headers,'Content-Range':f'bytes */{len(data)}'})
    if partial:
        headers['Content-Range']=f'bytes {start}-{end}/{len(data)}'
    response=Response(data[start:end+1] if frappe.request.method!='HEAD' else b'',status=206 if partial else 200,mimetype='video/mp2t',headers=headers)
    response.headers['Content-Length']=str(end-start+1)
    return response
