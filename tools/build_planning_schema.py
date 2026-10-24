"""Rehab-owned team and area configuration. No clinical or native defaults."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
ROLES=('Rehab Manager','Rehab Physician','Rehab Therapist','Rehab Nurse','Rehab Clinical Reviewer','Rehab Auditor')
def field(name,label,kind='Data',options=None,**extra):
    return dict(fieldname=name,label=label,fieldtype=kind,**({'options':options} if options else {}),**extra)
def write(name,fields,child=False,controller=None,permissions=None):
    slug=name.lower().replace(' ','_');p=ROOT/slug;p.mkdir(exist_ok=True);(p/'__init__.py').touch()
    value=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',track_changes=1,allow_rename=0,autoname='hash',
        sort_field='modified',sort_order='DESC',field_order=[r['fieldname'] for r in fields],fields=fields,
        permissions=[] if child else [dict(role=role,read=1,select=1,**({'create':1,'write':1} if role=='Rehab Manager' else {})) for role in ROLES])
    if permissions is not None:value['permissions']=permissions
    if child:value['istable']=1;value['editable_grid']=1
    (p/(slug+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    controller=controller or ('Document' if child else 'PlanningMaster')
    imports={'Document':'from frappe.model.document import Document','PlanningMaster':'from rehab.planning_masters import PlanningMaster','DisplayScopeDocument':'from rehab.display_scope import DisplayScopeDocument','SchedulingRunDocument':'from rehab.optimization_models import SchedulingRunDocument'}
    (p/(slug+'.py')).write_text(imports[controller]+'\n\n\nclass '+name.replace(' ','')+'('+controller+'):\n    pass\n',encoding='utf-8')
common=[field('company','所属机构','Link','Company',reqd=1,search_index=1),field('department','所属科室','Link','Medical Department',reqd=1,search_index=1)]
write('Rehab Therapy Team Member',[
    field('therapist','治疗师','Link','User',reqd=1,in_list_view=1),field('public_alias','大屏人员代号',reqd=1,in_list_view=1),
    field('valid_from','成员生效日期','Date',reqd=1,in_list_view=1),field('valid_to','成员截止日期','Date')],True)
write('Rehab Therapy Team',[field('team_name','治疗组名称',reqd=1,in_list_view=1),field('display_label','大屏治疗组代号'),*common,
    field('enabled','启用','Check',default='1'),field('members','治疗组成员','Table','Rehab Therapy Team Member',reqd=1),field('notes','管理说明','Small Text')])
write('Rehab Treatment Area',[field('area_name','区域名称',reqd=1,in_list_view=1),*common,
    field('display_label','大屏区域名称',reqd=1),field('enabled','启用','Check',default='1'),field('notes','区域说明','Small Text')])
write('Rehab Display Area',[field('area','允许展示区域','Link','Rehab Treatment Area',reqd=1,in_list_view=1)],True)
write('Rehab Display Scope',[
    field('scope_title','展示授权名称',reqd=1,in_list_view=1),field('display_user','专用大屏账号','Link','User',reqd=1,search_index=1,permlevel=1),
    field('company','所属机构','Link','Company',reqd=1,search_index=1,permlevel=1),field('enabled','启用','Check',default='1'),
    field('areas','授权区域','Table','Rehab Display Area',reqd=1,permlevel=1),field('granted_by','授权依据账号','Link','User',read_only=1,permlevel=1),
    field('notes','展示用途与授权说明','Small Text',reqd=1,permlevel=1)],controller='DisplayScopeDocument',permissions=[
        dict(role='Rehab Manager',read=1,select=1,create=1,write=1),dict(role='Rehab Auditor',read=1,select=1),
        dict(role='Rehab Manager',permlevel=1,read=1,write=1),dict(role='Rehab Auditor',permlevel=1,read=1)])
requests=[field('rehab_order','康复医嘱','Link','Rehab Order',reqd=1),field('patient','患者','Link','Patient',reqd=1),
    field('requested_count','请求次数','Int',reqd=1),field('duration','治疗时长分钟','Int',reqd=1),field('order_modified','原医嘱版本','Datetime',reqd=1),
    field('order_digest','原医嘱内容摘要'),field('risk_digest','注意事项核对摘要',reqd=1)]
for row in requests:row['read_only']=1
write('Rehab Scheduling Request',requests,True)
run=[field('company','所属机构','Link','Company',reqd=1,search_index=1),field('operator','排程人员','Link','User',reqd=1,search_index=1),
    field('status','方案状态','Select','Ready\nInfeasible\nUnsolved\nApplied\nCancelled',reqd=1,in_list_view=1),
    field('plan_kind','方案方式','Select','Optimized\nManual adjusted',reqd=1),field('requests','申请医嘱','Table','Rehab Scheduling Request',reqd=1),
    field('starts_on','计划开始日期','Date',reqd=1),field('ends_on','计划结束日期','Date',reqd=1),field('policy_json','排程规则','Code','JSON',reqd=1),
    field('request_payload_digest','请求内容摘要',reqd=1,hidden=1),field('request_key','请求键',reqd=1,unique=1,hidden=1),
    field('input_snapshot','内部计算输入','Code','JSON',hidden=1,permlevel=1),field('result_json','排程方案与原始证明','Code','JSON',hidden=1,permlevel=1),
    field('content_digest','方案内容摘要',reqd=1),field('created_at','生成时间','Datetime',reqd=1),
    field('applied_by','保存排程人员','Link','User'),field('applied_at','保存排程时间','Datetime'),field('task_names','已创建任务','Code','JSON',hidden=1,permlevel=1),
    field('close_reason','取消或调整说明','Small Text')]
for row in run:row['read_only']=1
write('Rehab Scheduling Run',run,controller='SchedulingRunDocument',permissions=[dict(role=role,read=1,select=1) for role in ROLES])
