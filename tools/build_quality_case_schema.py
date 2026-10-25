from pathlib import Path
import json
R=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
ROLES=('Rehab Manager','Rehab Physician','Rehab Clinical Reviewer','Rehab Auditor')
def f(name,label,kind='Data',options=None,**extra):return dict(fieldname=name,label=label,fieldtype=kind,read_only=1,**({'options':options} if options else {}),**extra)
def write(name,fields):
    slug=name.lower().replace(' ','_');p=R/slug;p.mkdir(exist_ok=True);(p/'__init__.py').touch()
    (p/(slug+'.py')).write_text('from rehab.quality_case_models import QualityCaseDocument\n\nclass '+name.replace(' ','')+'(QualityCaseDocument):\n    pass\n',encoding='utf-8')
    for row in fields:
        if row['fieldname'] in ('company','patient','department','inpatient_record','quality_case','status','created_by'):row['search_index']=1
    model=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',autoname='hash',track_changes=1,allow_rename=0,
        field_order=[r['fieldname'] for r in fields],fields=fields,permissions=[dict(role=role,read=1,select=1) for role in ROLES])
    (p/(slug+'.json')).write_text(json.dumps(model,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
write('Rehab Quality Case',[
 f('inpatient_record','住院记录','Link','Inpatient Record',reqd=1,in_list_view=1),f('patient','患者','Link','Patient',reqd=1),f('company','机构','Link','Company',reqd=1),f('department','病例科室','Link','Medical Department',reqd=1),
 f('status','核对状态','Select','Draft\nIn Review\nVerified\nSuperseded\nWithdrawn',reqd=1,in_list_view=1),f('created_by','抽取人','Link','User',reqd=1),f('last_edited_by','最近编辑人','Link','User',reqd=1),
 f('content_json','临床声明及实际发生时间','Code','JSON',hidden=1),f('content_digest','临床证据摘要',hidden=1),f('source_json','实际住院及归档量表快照','Code','JSON',hidden=1),f('source_digest','原始来源摘要',hidden=1),
 f('refs_json','受保护来源索引','Code','JSON',hidden=1,permlevel=1),f('result_json','三态病例结果','Code','JSON',hidden=1),
 f('reviewer','指定独立审核人','Link','User'),f('reviewed_by','实际审核人','Link','User'),f('reviewed_at','审核时间','Datetime'),f('review_note','审核说明','Small Text'),
 f('correction_of','修订原版','Link','Rehab Quality Case'),f('active_key','每次住院唯一有效版',hidden=1,unique=1),f('request_key','请求唯一键',hidden=1,unique=1),f('request_digest','请求摘要',hidden=1)])
write('Rehab Quality Case Event',[f('quality_case','病例证据','Link','Rehab Quality Case',reqd=1),f('actor','人员','Link','User',reqd=1),f('action','操作',reqd=1),f('reason','说明','Small Text'),f('event_time','发生时间','Datetime',reqd=1),f('content_digest','临床证据摘要',hidden=1),f('source_digest','原始来源摘要',hidden=1)])
print('Generated two own case evidence doctypes; no native changes.')
