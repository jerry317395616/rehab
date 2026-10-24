"""Generate only the controlled care-course documents."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
ROLES=('Rehab Manager','Rehab Physician','Rehab Clinical Reviewer','Rehab Therapist','Rehab Nurse','Rehab Auditor')
def f(name,label,kind='Data',options=None,**extra):
    return {'fieldname':name,'label':label,'fieldtype':kind,'read_only':1,**({'options':options} if options else {}),**extra}
def write(name,fields,controller,child=False,**extra):
    slug=name.lower().replace(' ','_');root=ROOT/slug;root.mkdir(exist_ok=True)
    for row in fields:
        if row['fieldname'] in ('rehab_order','care_course','patient','company','status','node_key','current_task'):row['search_index']=1
    data={'doctype':'DocType','name':name,'module':'Rehab','custom':0,'engine':'InnoDB','track_changes':1,
        'autoname':'hash','allow_rename':0,'sort_field':'modified','sort_order':'DESC','istable':int(child),
        'field_order':[r['fieldname'] for r in fields],'fields':fields,
        'permissions':[] if child else [{'role':role,'read':1,'select':1} for role in ROLES],**extra}
    (root/'__init__.py').touch()
    (root/(slug+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
    (root/(slug+'.py')).write_text(f'from rehab.course_models import {controller}\nclass {name.replace(" ","")}({controller}):\n    pass\n',encoding='utf-8')
write('Rehab Course Node',[f('node_key','节点编号'),f('node_label','节点名称',reqd=1,in_list_view=1),
    f('stage','评估阶段','Select','Initial\nInterim\nFinal',reqd=1,in_list_view=1),f('session_number','本疗程序号','Int',reqd=1,in_list_view=1),
    f('assigned_to','指定评估人','Link','User',reqd=1,in_list_view=1),f('assigned_role','指定角色',reqd=1),
    f('required_vitals','必填生命体征','Code','JSON'),f('require_pain','必须明确疼痛评估','Check'),
    f('assessment_template','必需量表','Link','Patient Assessment Template')],'CourseNodeDocument',child=True)
write('Rehab Care Course',[f('rehab_order','康复医嘱','Link','Rehab Order',reqd=1,in_list_view=1),
    f('patient','患者','Link','Patient',reqd=1),f('patient_name','患者姓名',in_list_view=1),f('company','机构','Link','Company',reqd=1),
    f('department','科室','Link','Medical Department'),f('therapy_type','治疗项目','Link','Therapy Type',in_list_view=1),f('care_setting','诊疗场景'),
    f('status','状态','Select','Draft\nActive\nCompleted\nTerminated',in_list_view=1),f('created_by','建立人','Link','User',reqd=1),
    f('baseline_completed_count','建档前已完成次数','Int'),f('session_count','本疗程计划次数','Int',reqd=1),
    f('continuation_reason','接续疗程说明','Small Text'),f('clinical_reference','疗程节点设置依据','Small Text'),
    f('nodes','关键疗程节点','Table','Rehab Course Node',reqd=1),f('order_digest','原医嘱摘要',hidden=1),
    f('policy_snapshot','已审核节点策略','Code','JSON',hidden=1),f('policy_digest','节点策略摘要',hidden=1),
    f('activated_by','临床审核人','Link','User'),f('activated_at','启用时间','Datetime'),f('review_note','审核说明','Small Text'),
    f('current_task','尚未闭合执行','Link','Rehab Treatment Task'),f('closed_by','关闭人','Link','User'),f('closed_at','关闭时间','Datetime'),
    f('close_reason','疗程总结或终止原因','Small Text'),f('request_key','建立请求键',unique=1,hidden=1),f('request_payload_digest','建立请求摘要',hidden=1)],
    'CourseDocument',title_field='patient_name',search_fields='patient_name,rehab_order,therapy_type')
write('Rehab Course Evaluation',[f('care_course','康复疗程','Link','Rehab Care Course',reqd=1),f('node_key','节点编号',reqd=1,in_list_view=1),
    f('patient','患者','Link','Patient',reqd=1),f('company','机构','Link','Company',reqd=1),f('recorded_by','评估记录人','Link','User',reqd=1,in_list_view=1),
    f('status','状态','Select','Draft\nSubmitted\nCancelled',in_list_view=1),f('observed_at','实际观察时间','Datetime'),
    f('node_snapshot','节点策略快照','Code','JSON',hidden=1),f('observations_json','生命体征与疼痛数据','Code','JSON',hidden=1),
    f('assessment_task','已归档量表评估','Link','Rehab Assessment Task'),f('assessment_snapshot','量表评估来源快照','Code','JSON',hidden=1),
    f('clinical_summary','节点评估与疗效结论','Small Text'),f('adverse_event','发现不良事件','Select','\nNo\nYes'),
    f('adverse_notes','不良事件经过与处置','Small Text'),f('submitted_at','确认归档时间','Datetime'),f('signature_status','多方签章状态'),
    f('content_digest','归档内容摘要',hidden=1),f('record_key','节点活动唯一键',unique=1,hidden=1),
    f('cancel_reason','取消草稿原因','Small Text'),f('cancelled_by','取消人','Link','User'),f('cancelled_at','取消时间','Datetime')],
    'EvaluationDocument',is_submittable=1,search_fields='care_course,patient,node_key')
write('Rehab Course Event',[f('care_course','康复疗程','Link','Rehab Care Course',reqd=1),f('action','操作',reqd=1,in_list_view=1),
    f('actor','操作人','Link','User',reqd=1),f('event_time','操作时间','Datetime',reqd=1,in_list_view=1),f('reason','说明','Small Text'),
    f('evaluation','节点评估','Link','Rehab Course Evaluation'),f('before_snapshot','操作前','Code','JSON'),f('after_snapshot','操作后','Code','JSON')],
    'CourseEventDocument')
