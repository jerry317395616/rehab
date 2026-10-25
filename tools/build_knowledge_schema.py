"""Rehab-owned content and media registration; no native schema or role changes."""
from pathlib import Path
import json
ROOT=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
ROLES=('Rehab Manager','Rehab Physician','Rehab Therapist','Rehab Nurse','Rehab Clinical Reviewer','Rehab Auditor')

def f(name,label,kind='Data',options=None,**extra):
    return dict(fieldname=name,label=label,fieldtype=kind,read_only=1,**({'options':options} if options else {}),**extra)

def write(name,fields,child=False):
    slug=name.lower().replace(' ','_');root=ROOT/slug;root.mkdir(exist_ok=True);(root/'__init__.py').touch()
    base='Document' if child else 'KnowledgeDocument'
    imported='from frappe.model.document import Document' if child else 'from rehab.knowledge_models import KnowledgeDocument'
    (root/(slug+'.py')).write_text(imported+f'\n\nclass {name.replace(" ","")}({base}):\n    pass\n',encoding='utf-8')
    for field in fields:
        if field['fieldname'] in ('company','family','status','article','created_by','review_due_on','audience','media'):
            field['search_index']=1
    data=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',track_changes=0 if child else 1,allow_rename=0,
        autoname='hash',sort_field='modified',sort_order='DESC',field_order=[r['fieldname'] for r in fields],fields=fields,
        permissions=[] if child else [dict(role=role,read=1,select=1) for role in ROLES],**({'istable':1} if child else {}))
    (root/(slug+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')

write('Rehab Knowledge Media Link',[f('media','素材','Link','Rehab Knowledge Media',reqd=1),f('sha256','素材摘要',hidden=1)],True)
write('Rehab Knowledge Article',[
    f('title','知识标题',reqd=1,in_list_view=1,length=200),f('company','机构','Link','Company',reqd=1),f('family','知识系列',reqd=1),
    f('version','版本','Int',reqd=1),f('version_key','版本唯一键',unique=1,hidden=1),f('status','状态','Select','Draft\nIn Review\nPublished\nSuperseded\nWithdrawn\nDiscarded',in_list_view=1),
    f('audience','用途','Select','Professional\nEducation',reqd=1),f('category','分类',reqd=1),f('impairment','功能障碍分类'),f('public_access','允许患者公开页展示','Check'),
    f('review_due_on','复审日期','Date',reqd=1),f('content_json','完整内容及权属说明','Code','JSON',reqd=1,hidden=1),f('content_digest','内容摘要',hidden=1),
    f('search_text','检索正文','Code',hidden=1),f('media','内容使用的素材','Table','Rehab Knowledge Media Link'),
    f('created_by','本版作者','Link','User',reqd=1),f('last_edited_by','最近编辑人','Link','User',reqd=1),f('last_edited_at','最近编辑时间','Datetime'),
    f('reviewer','指定临床审核人','Link','User'),f('submitted_at','送审时间','Datetime'),
    f('reviewed_by','审核人','Link','User'),f('reviewed_at','审核时间','Datetime'),f('review_note','审核意见','Small Text'),f('published_at','发布时间','Datetime'),
    f('withdrawn_by','撤回或弃用人','Link','User'),f('withdrawn_at','撤回或弃用时间','Datetime'),f('withdraw_reason','撤回或弃用原因','Small Text'),
    f('active_key','当前发布版本键',unique=1,hidden=1),f('request_key','建立请求键',unique=1,hidden=1),f('request_payload_digest','建立请求摘要',hidden=1)])
write('Rehab Knowledge Media',[
    f('title','素材名称',reqd=1,in_list_view=1,length=200),f('company','机构','Link','Company',reqd=1),f('family','所属知识系列',reqd=1),
    f('created_by','上传人','Link','User',reqd=1),f('status','状态','Select','Uploading\nReady',in_list_view=1),
    f('rights_basis','权属','Select','Original\nPermission',reqd=1),f('rights_note','权属及使用依据','Small Text',reqd=1),
    f('contains_patient_information','含可识别患者资料','Select','No\nYes',reqd=1),f('consent_reference','患者资料使用授权依据','Small Text'),
    f('file','原生私有文件登记','Link','File',hidden=1,permlevel=1),f('storage_key','私有字节存储键',hidden=1,permlevel=1),f('sha256','字节摘要',hidden=1),
    f('original_sha256','上传原始字节摘要',hidden=1),f('byte_size','实际字节数','Int'),f('mime_type','媒体类型'),f('extension','扩展名'),
    f('media_kind','素材用途','Select','Image\nVideo\nDocument'),f('width','宽度','Int'),f('height','高度','Int'),f('duration','视频秒数','Float'),
    f('request_key','上传请求键',unique=1,hidden=1),f('request_payload_digest','上传请求摘要',hidden=1)])
write('Rehab Knowledge Event',[
    f('article','知识版本','Link','Rehab Knowledge Article',reqd=1),f('action','操作',reqd=1,in_list_view=1),f('actor','操作人','Link','User',reqd=1),
    f('event_time','时间','Datetime',reqd=1),f('reason','说明','Small Text'),f('before_status','原状态'),f('after_status','新状态'),f('content_digest','当时内容摘要',hidden=1)])
