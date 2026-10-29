"""Live original authority for layouts and every private generated asset."""
import json
import frappe
from rehab.brand_rules import DESIGN,EVENT,OUTPUT,normalize,image_names
from rehab.brand_models import validate_record,GENERATED
from rehab.discipline_sources import read_work,active,can_write,native
from rehab.discipline_rules import ASSET
from rehab.assistant_sources import access_fields
from rehab.insurance_sources import own_fields
from rehab.knowledge_api import fresh_authority
from rehab.patient_portal_rules import digest,text
from rehab.protocol_api import checked

FIELDS={'name','company','project','work','title','version','base_design','created_by','content_json','content_digest','source_json','source_digest','state_digest','status','exported_by','exported_at','modified'}

def deny(message='当前账号没有设计及其全部原始素材的权限。'):frappe.throw(message,frappe.PermissionError)

def scope(name,write=False):
    w,p=read_work(name)
    state=frappe.db.get_value('User',frappe.session.user,['enabled','user_type'],as_dict=True)
    if not state or not state.enabled or state.user_type!='System User' or not own_fields(DESIGN,FIELDS):deny()
    if write:
        active(p,w)
        if not can_write(w,p):deny()
    return w,p

def asset_checked(name,w,p,verify_bytes=False):
    from rehab.discipline_media import asset
    from rehab.video_edit_sources import bytes_checked
    a,_,_=asset(checked(text,name,'设计图片编号'),verify_bytes)
    if (a.company,a.project,a.work)!=(p.company,p.name,w.name) or a.media_kind!='Image' or a.extension not in ('png','jpg','webp') or not a.no_patient_information:deny('只能选用本任务已核对的私有静态图片。')
    if verify_bytes:bytes_checked(a,False)
    return a

def snapshot(w,p,value,verify_bytes=False,reserve=False):
    from rehab.video_edit_sources import bounded,TRAIL
    token=TRAIL.set((*TRAIL.get(),('brand_pending',w.name))) if reserve else None
    try:
        with bounded() as budget:
            if reserve:budget['nodes'].add(('brand_pending',w.name))
            rows={}
            for name in image_names(value):
                a=asset_checked(name,w,p,verify_bytes);rows[name]={k:a.get(k) for k in ('name','sha256','byte_size','media_kind','mime_type','width','height','rights_basis','rights_note','no_patient_information')}
                if value['rights_basis']=='Original' and a.rights_basis!='Original':frappe.throw('含授权图片的设计不能登记为全部原创。')
            refs=[]
            if p.native_project:refs.append(native('Project',p.native_project,p.company))
            if w.native_task:refs.append(native('Task',w.native_task,p.company,p.native_project))
            return dict(company=p.company,project=p.name,work=w.name,work_digest=w.content_digest,assets=rows,references=refs)
    finally:
        if token is not None:TRAIL.reset(token)

def current(d,write=False,verify_bytes=False,reserve=False):
    value,frozen,outputs=validate_record(d);w,p=scope(d.work,write)
    if (d.company,d.project)!=(p.company,p.name):deny()
    for ref in frozen.get('references',[]):native(ref['doctype'],ref['name'],d.company)
    actual=snapshot(w,p,value,verify_bytes,reserve);return value,w,p,digest(actual)==d.source_digest

def read(name,write=False,verify_bytes=False,reserve=False):
    d=frappe.get_doc(DESIGN,checked(text,name,'品牌设计编号'))
    with fresh_authority():value,w,p,unchanged=current(d,write,verify_bytes,reserve)
    return d,value,w,p,unchanged

def guard(a,budget,verify_bytes=False):
    # Called only after the shared current asset registration/authority check.
    if not frappe.db.table_exists(DESIGN):return
    parent=a.get('derived_brand_design');names=frappe.db.sql('select name from `tabRehab Brand Design` where name=%s',(parent,)) if parent else []
    # The second retained direction is an indexed native relation, not a
    # caller-supplied field; a detached marker cannot remove provenance.
    links=frappe.db.sql('select design,asset,page,format,company,work,sha256,byte_size from `tabRehab Brand Output` where asset=%s limit 2',(a.name,),as_dict=True)
    if not links and not parent:return
    if not own_fields(OUTPUT,{'design','asset','page','format','company','work','sha256','byte_size'}):deny()
    if not parent or len(names)!=1 or len(links)!=1 or links[0].design!=parent:frappe.throw('设计成片与原导出版本的双向关联不一致。')
    from rehab.video_edit_sources import TRAIL,bytes_checked
    node=('brand',parent);trail=TRAIL.get()
    if node in trail or len(trail)>=5:frappe.throw('设计素材派生来源循环或超过5层，请缩小范围。')
    budget['nodes'].add(node)
    if len(budget['nodes'])>128:frappe.throw('完整派生来源超过128版，请缩小范围。')
    marker=(a.name,frappe.session.user,verify_bytes,len(trail))
    if marker in budget['derived']:return
    token=TRAIL.set((*trail,node))
    try:
        d=frappe.get_doc(DESIGN,parent);value,frozen,outputs=validate_record(d);w,p=scope(d.work)
        if d.status!='Exported' or (d.company,d.project,d.work)!=(a.company,a.project,a.work):deny()
        output=next((o for o in outputs if o['asset']==a.name),None)
        if not output or (output['sha256'],output['byte_size'])!=(a.sha256,a.byte_size):frappe.throw('导出素材字节与设计登记不一致。')
        if any((links[0].get(k) or '')!=v if k=='page' else links[0].get(k)!=v for k,v in output.items()) or (links[0].company,links[0].work)!=(a.company,a.work):frappe.throw('设计导出关联与实际版本不一致。')
        kind=output['format'];expected={'PNG':('image/png','png','Image'),'SVG':('image/svg+xml','svg','Document'),'PDF':('application/pdf','pdf','Document')}[kind]
        if (a.mime_type,a.extension,a.media_kind)!=expected or (a.rights_basis,a.rights_note)!=(value['rights_basis'],value['rights_note']) or not a.no_patient_information:frappe.throw('导出类型或权属与设计不一致。')
        if kind!='PDF':
            page=next(p for p in value['pages'] if p['id']==output['page'])
            if (a.width,a.height)!=(page['width'],page['height']):frappe.throw('导出尺寸与设计画板不一致。')
        for ref in frozen.get('references',[]):native(ref['doctype'],ref['name'],d.company)
        for source in frozen['assets'].values():
            original=asset_checked(source['name'],w,p,verify_bytes)
            if any(original.get(k)!=v for k,v in source.items()):frappe.throw('设计引用的原图片依据已变化。')
        if verify_bytes:bytes_checked(a,False)
        budget['derived'].add(marker)
    finally:TRAIL.reset(token)

def validate_generated_asset(a):
    d=frappe.get_doc(DESIGN,a.derived_brand_design);value,_,_=validate_record(d)
    context=GENERATED.get()
    if not context or context[0]!=d.name or d.status!='Saved' or context[1]!=frappe.session.user or (a.company,a.project,a.work)!=(d.company,d.project,d.work):deny('设计文件只能由实际导出过程登记。')
    if (a.rights_basis,a.rights_note)!=(value['rights_basis'],value['rights_note']) or not a.no_patient_information:deny('生成文件不属于当前明确导出。')
    if a.status=='Ready':
        expected=context[2].get(a.name)
        if not expected or any(a.get(k)!=v for k,v in expected.items()):frappe.throw('登记的设计素材与实际生成字节不一致。')
