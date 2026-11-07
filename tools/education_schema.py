"""Generate native app DocType fixtures; never modifies a running site's rows."""
import json
from pathlib import Path
root=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
roles=['Rehab Manager','Rehab Physician','Rehab Therapist','Rehab Nurse','Rehab Clinical Reviewer','Rehab Auditor']
def field(name,label,kind='Data',options=None,required=False,unique=False,index=False):
    row=dict(fieldname=name,label=label,fieldtype=kind,read_only=1)
    if options:row['options']=options
    if required:row['reqd']=1
    if unique:row.update(unique=1,hidden=1)
    if index:row['search_index']=1
    if kind=='Data':row['length']=255
    return row
common=[field('patient','患者','Link','Patient',True,index=True),field('company','机构','Link','Company',True,index=True)]
specs={
 'Rehab Patient Education':[
    field('access','患者服务授权','Link','Rehab Patient Access',True,index=True),*common,
    field('portal_user','本人账号','Link','User',True),field('article','资料版本','Link','Rehab Knowledge Article',True,index=True),
    field('title','资料标题',required=True),field('category','分类',required=True),field('status','状态','Select','Draft\nAvailable\nWithdrawn\nDeleted',True,index=True),
    field('content_json','冻结的发送内容','Code','JSON',True),field('content_digest','内容摘要',required=True),field('staff_note','患者可见说明','Small Text',required=True),
    field('created_by','实际建立人','Link','User',True),field('sent_by','实际发送人','Link','User'),field('sent_at','患者服务可查时间','Datetime',index=True),
    field('consent','宣教服务确认','Link','Rehab Education Consent'),field('consent_digest','服务确认摘要'),
    field('opened_at','首次打开','Datetime'),field('acknowledged_at','确认收到','Datetime'),
    field('closed_by','撤回或删除人','Link','User'),field('closed_at','撤回或删除时间','Datetime'),field('close_reason','撤回或删除说明','Small Text'),
    field('active_key','当前记录键',unique=True),field('request_key','请求键',unique=True),field('request_digest','请求摘要',required=True)],
 'Rehab Education Consent':[
    field('access','患者服务授权','Link','Rehab Patient Access',True,index=True),*common,field('portal_user','实际本人账号','Link','User',True),
    field('policy_json','固定服务范围','Code','JSON',True),field('policy_digest','服务范围摘要',required=True),field('status','状态','Select','Active\nRevoked',True),
    field('confirmed_at','本人开启时间','Datetime',required=True),field('revoked_at','本人关闭时间','Datetime'),field('revoke_reason','关闭说明','Small Text'),
    field('active_key','有效服务键',unique=True)],
 'Rehab Education Event':[
    field('assignment','患者宣教','Link','Rehab Patient Education',index=True),field('consent','宣教服务确认','Link','Rehab Education Consent',index=True),*common,
    field('action','实际操作',required=True),field('actor','实际操作账号','Link','User',True),field('event_time','实际时间','Datetime',required=True),
    field('reason','说明','Small Text',required=True),field('source_digest','来源摘要',required=True)]}
for name,fields in specs.items():
    slug=name.lower().replace(' ','_');directory=root/slug;directory.mkdir(exist_ok=True)
    doc=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',autoname='hash',track_changes=1,allow_rename=0,
        field_order=[row['fieldname'] for row in fields],fields=fields,permissions=[dict(role=role,read=1,select=1) for role in roles])
    (directory/(slug+'.json')).write_text(json.dumps(doc,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    (directory/'__init__.py').write_text('',encoding='utf-8')
    (directory/(slug+'.py')).write_text('from rehab.education_models import EducationDocument\n\nclass '+name.replace(' ','')+'(EducationDocument):\n    pass\n',encoding='utf-8')
print('EDUCATION_NATIVE_DOCTYPES',len(specs))
