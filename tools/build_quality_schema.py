from pathlib import Path
import json
ROOT=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
ALL=('Rehab Manager','Rehab Physician','Rehab Clinical Reviewer','Rehab Nurse','Rehab Therapist','Rehab Auditor')
QA=('Rehab Manager','Rehab Physician','Rehab Clinical Reviewer','Rehab Auditor')
def f(n,label,kind='Data',options=None,**extra):
    # Controlled hidden workflow payloads are required by model validation;
    # hidden+mandatory without a default prevents native permission customization.
    if extra.get('hidden'):extra.pop('reqd',None)
    return dict(fieldname=n,label=label,fieldtype=kind,read_only=1,**({'options':options} if options else {}),**extra)
def write(name,base,fields,roles):
    slug=name.lower().replace(' ','_');folder=ROOT/slug;folder.mkdir(exist_ok=True);(folder/'__init__.py').touch()
    module,klass=base.split(':');(folder/(slug+'.py')).write_text(f'from rehab.{module} import {klass}\n\nclass '+name.replace(' ','')+f'({klass}):\n    pass\n',encoding='utf-8')
    for field in fields:
        if field['fieldname'] in ('company','department','status','report','actor','catalog_version','period_start','period_end'):field['search_index']=1
    data=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',track_changes=1,allow_rename=0,autoname='hash',sort_field='modified',sort_order='DESC',field_order=[r['fieldname'] for r in fields],fields=fields,permissions=[dict(role=r,read=1,select=1) for r in roles])
    (folder/(slug+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
write('Rehab Screening Census','census_models:CensusDocument',[
 f('company','机构','Link','Company',reqd=1),f('department','筛选科室','Link','Medical Department'),f('actor','请求人','Link','User',reqd=1),f('status','状态','Select','Queued\nCompleted\nFailed',reqd=1,in_list_view=1),
 f('requested_at','请求时间','Datetime',reqd=1),f('finished_at','完成时间','Datetime'),f('scanned','完整采集患者数','Int'),f('complete_scope','数据库内所选范围完整授权','Check'),f('unavailable_rules','字段权限不可用规则数','Int'),
 f('refs_json','原始来源与规则','Code','JSON',reqd=1,hidden=1,permlevel=1),f('data_json','冻结统计数据','Code','JSON',hidden=1,permlevel=1),f('data_digest','快照摘要',hidden=1),f('error_note','未完成说明','Small Text'),f('request_key','请求唯一键',unique=1,hidden=1),f('request_digest','请求摘要',hidden=1)],ALL)
write('Rehab Quality Report','quality_models:QualityDocument',[
 f('title','报表名称',length=200,reqd=1,in_list_view=1),f('company','机构','Link','Company',reqd=1),f('department','质控科室','Link','Medical Department'),f('period_start','统计开始日期','Date',reqd=1),f('period_end','统计结束日期','Date',reqd=1),f('catalog_version','指标定义版本',reqd=1),f('status','状态','Select','Draft\nIn Review\nApproved\nSuperseded\nWithdrawn',reqd=1,in_list_view=1),
 f('source_dataset','冻结取数来源','Link','Rehab Quality Dataset',no_copy=1,search_index=1),f('content_json','统计口径与人工核验原始量','Code','JSON',reqd=1,hidden=1),f('content_digest','原始量摘要',reqd=1,hidden=1),f('definition_json','固定指标定义','Code','JSON',reqd=1,hidden=1),f('definition_digest','定义摘要',reqd=1,hidden=1),f('result_json','固定计算结果','Code','JSON',reqd=1,hidden=1),
 f('created_by','填报人','Link','User',reqd=1),f('last_edited_by','最近编辑人','Link','User',reqd=1),f('reviewer','独立审核人','Link','User'),f('reviewed_by','实际审核人','Link','User'),f('reviewed_at','审核时间','Datetime'),f('review_note','审核说明','Small Text'),f('correction_of','修订原报表','Link','Rehab Quality Report'),f('active_key','同期间口径审核版键',unique=1,hidden=1),f('request_key','请求唯一键',unique=1,hidden=1),f('request_digest','请求摘要',hidden=1)],QA)
write('Rehab Quality Event','quality_models:QualityDocument',[
 f('report','质控报表','Link','Rehab Quality Report',reqd=1),f('actor','人员','Link','User',reqd=1),f('action','操作',reqd=1),f('reason','说明','Small Text'),f('event_time','时间','Datetime',reqd=1),f('content_digest','数据摘要',hidden=1)],QA)
write('Rehab Quality Source Check','quality_models:QualityDocument',[
 f('company','机构','Link','Company',reqd=1),f('source','登记来源',reqd=1),f('actor','比对人','Link','User',reqd=1),f('checked_at','比对时间','Datetime',reqd=1),f('status','状态','Select','Matched\nChanged\nUnavailable',reqd=1),f('expected_sha256','已核对原文摘要'),f('observed_sha256','本次文件摘要'),f('note','比对结论','Small Text')],QA)
