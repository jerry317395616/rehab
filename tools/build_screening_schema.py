"""Generate only app-owned, workflow-controlled screening tables."""
from pathlib import Path
import json
ROOT=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
ROLES=('Rehab Manager','Rehab Physician','Rehab Therapist','Rehab Nurse','Rehab Clinical Reviewer','Rehab Auditor')


def f(name,label,kind='Data',options=None,**extra):
    return dict(fieldname=name,label=label,fieldtype=kind,read_only=1,**({'options':options} if options else {}),**extra)


def write(name,fields):
    slug=name.lower().replace(' ','_');folder=ROOT/slug;folder.mkdir(exist_ok=True);(folder/'__init__.py').touch()
    (folder/(slug+'.py')).write_text('from rehab.screening_models import ScreeningDocument\n\nclass '+name.replace(' ','')+'(ScreeningDocument):\n    pass\n',encoding='utf-8')
    for field in fields:
        if field['fieldname'] in ('company','rule','patient','inpatient_record','recipient','status','family','screening_case'):field['search_index']=1
    data=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',track_changes=1,allow_rename=0,autoname='hash',sort_field='modified',sort_order='DESC',
        field_order=[r['fieldname'] for r in fields],fields=fields,permissions=[dict(role=role,read=1,select=1) for role in ROLES])
    (folder/(slug+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')


write('Rehab Screening Rule',[
 f('title','规则名称',reqd=1,length=200,in_list_view=1),f('company','机构','Link','Company',reqd=1),f('family','规则系列',reqd=1),f('version','版本','Int',reqd=1),f('version_key','版本唯一键',hidden=1,unique=1),
 f('status','状态','Select','Draft\nIn Review\nPublished\nSuperseded\nWithdrawn',reqd=1,in_list_view=1),f('recipient','站内收件人','Link','User',reqd=1),
 f('content_json','规则内容','Code','JSON',reqd=1,hidden=1),f('content_digest','内容摘要',reqd=1,hidden=1),f('created_by','本版作者','Link','User',reqd=1),f('last_edited_by','最近编辑人','Link','User',reqd=1),
 f('reviewer','指定审核人','Link','User'),f('reviewed_by','发布审核人','Link','User'),f('reviewed_at','发布时间','Datetime'),f('review_note','审核说明','Small Text'),
 f('active_key','当前版本键',unique=1,hidden=1),f('request_key','请求键',unique=1,hidden=1),f('request_digest','请求摘要',hidden=1),f('scan_cursor','扫描游标',hidden=1)])
write('Rehab Screening Case',[
 f('rule','规则版本','Link','Rehab Screening Rule',reqd=1,in_list_view=1),f('patient','患者','Link','Patient',reqd=1,in_list_view=1),f('company','机构','Link','Company',reqd=1),
 f('inpatient_record','来源住院号','Link','Inpatient Record',reqd=1),f('recipient','站内收件人','Link','User',reqd=1),f('status','复核状态','Select','New\nConfirmed\nDismissed\nAssigned',reqd=1,in_list_view=1),
 f('source_digest','首次匹配依据摘要',reqd=1,hidden=1),f('source_vital','首次来源体征','Link','Vital Signs',hidden=1),f('case_key','规则住院唯一键',unique=1,hidden=1),
 f('reviewed_by','复核人','Link','User'),f('reviewed_at','复核时间','Datetime'),f('review_note','复核意见','Small Text'),f('review_digest','复核依据摘要',hidden=1),f('batch','评估分派批次','Link','Rehab Screening Batch')])
write('Rehab Screening Event',[
 f('rule','规则版本','Link','Rehab Screening Rule',reqd=1),f('screening_case','筛查记录','Link','Rehab Screening Case'),f('actor','操作人','Link','User',reqd=1),
 f('action','操作',reqd=1),f('reason','说明','Small Text'),f('event_time','时间','Datetime',reqd=1),f('source_digest','依据摘要',hidden=1),
 f('source_vital','当时来源体征','Link','Vital Signs',hidden=1),f('source_json','当时的原始筛查输入','Code','JSON',hidden=1,permlevel=1)])
write('Rehab Screening Batch',[
 f('actor','分派人','Link','User',reqd=1),f('status','状态','Select','Building\nApplied',reqd=1),f('cases_json','实际筛查记录','Code','JSON',reqd=1,hidden=1,permlevel=1),
 f('tasks_json','实际评估任务','Code','JSON',reqd=1,hidden=1,permlevel=1),f('request_key','批次请求键',unique=1,hidden=1),f('request_digest','批次请求摘要',reqd=1,hidden=1)])
