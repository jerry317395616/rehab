from pathlib import Path
import json
R=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype';ROLES=('Rehab Manager','Rehab Physician','Rehab Clinical Reviewer','Rehab Auditor')
def f(n,label,kind='Data',options=None,**extra):return dict(fieldname=n,label=label,fieldtype=kind,read_only=1,**({'options':options} if options else {}),**extra)
def write(name,fields):
    slug=name.lower().replace(' ','_');p=R/slug;p.mkdir(exist_ok=True);(p/'__init__.py').touch()
    (p/(slug+'.py')).write_text('from rehab.quality_data_models import QualityDataDocument\n\nclass '+name.replace(' ','')+'(QualityDataDocument):\n    pass\n',encoding='utf-8')
    for row in fields:
        if row['fieldname'] in ('company','department','status','review_status','period_start','period_end','reference_type','reference_name','actor','resource_ledger'):row['search_index']=1
    obj=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',autoname='hash',track_changes=1,allow_rename=0,field_order=[v['fieldname'] for v in fields],fields=fields,permissions=[dict(role=role,read=1,select=1) for role in ROLES])
    (p/(slug+'.json')).write_text(json.dumps(obj,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
workflow=[f('reviewer','指定独立核验人','Link','User'),f('reviewed_by','实际核验人','Link','User'),f('reviewed_at','核验时间','Datetime'),f('review_note','核验说明','Small Text')]
write('Rehab Quality Resource Ledger',[
 f('company','机构','Link','Company',reqd=1),f('period_start','开始日期','Date',reqd=1),f('period_end','结束日期','Date',reqd=1),f('basis','床位与注册人员期间口径','Code'),
 f('status','状态','Select','Draft\nIn Review\nVerified\nSuperseded\nWithdrawn',reqd=1),f('content_json','有来源的五类资源','Code','JSON',hidden=1),f('content_digest','资源量摘要',hidden=1),
 f('created_by','编制人','Link','User',reqd=1),f('last_edited_by','最近编辑人','Link','User',reqd=1),*workflow,f('correction_of','修订原版','Link','Rehab Quality Resource Ledger'),
 f('active_key','期间口径有效版键',unique=1,hidden=1),f('request_key','请求唯一键',unique=1,hidden=1),f('request_digest','请求摘要',hidden=1)])
write('Rehab Quality Dataset',[
 f('company','机构','Link','Company',reqd=1),f('department','采集科室','Link','Medical Department'),f('period_start','开始日期','Date',reqd=1),f('period_end','结束日期','Date',reqd=1),f('mode','队列口径','Select','Admissions\nDischarges',reqd=1),
 f('actor','请求人','Link','User',reqd=1),f('status','采集状态','Select','Queued\nCompleted\nFailed',reqd=1),f('review_status','完整性核验状态','Select','Draft\nIn Review\nApproved\nReturned\nWithdrawn',reqd=1),
 f('resource_ledger','同期资源版','Link','Rehab Quality Resource Ledger'),f('coverage_reference','全院台账覆盖核对依据','Code'),f('requested_at','请求时间','Datetime',reqd=1),f('finished_at','采集完成时间','Datetime'),
 f('refs_json','受保护来源索引','Code','JSON',hidden=1,permlevel=1),f('data_json','冻结病例及31项原始量','Code','JSON',hidden=1,permlevel=1),f('data_digest','冻结摘要',hidden=1),f('error_note','未完成说明','Small Text'),*workflow,
 f('request_key','请求唯一键',unique=1,hidden=1),f('request_digest','请求摘要',hidden=1)])
write('Rehab Quality Data Event',[f('reference_type','来源类型','Select','Rehab Quality Resource Ledger\nRehab Quality Dataset',reqd=1),f('reference_name','来源记录','Dynamic Link','reference_type',reqd=1),f('actor','人员','Link','User',reqd=1),f('action','操作',reqd=1),f('reason','说明','Small Text'),f('event_time','时间','Datetime',reqd=1),f('digest','当时摘要',hidden=1)])
# Add only an own report link; preserve the established report schema and data.
p=R/'rehab_quality_report/rehab_quality_report.json';obj=json.loads(p.read_text(encoding='utf-8'))
if 'source_dataset' not in obj['field_order']:
    obj['field_order'].insert(obj['field_order'].index('content_json'),'source_dataset');obj['fields'].append(f('source_dataset','冻结取数来源','Link','Rehab Quality Dataset',no_copy=1,search_index=1))
p.write_text(json.dumps(obj,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
print('Three own quality data doctypes and one own report source link generated.')
