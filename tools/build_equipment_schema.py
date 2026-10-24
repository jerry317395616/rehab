"""Only Rehab-owned inspection, availability and audit tables."""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1] / 'rehab/rehab/doctype'
ROLES = ('Rehab Manager','Rehab Physician','Rehab Therapist','Rehab Nurse','Rehab Clinical Reviewer','Rehab Auditor')

def field(name,label,kind='Data',options=None,**extra):
    return dict(fieldname=name,label=label,fieldtype=kind,read_only=1,**({'options':options} if options else {}),**extra)

def write(name,fields):
    slug=name.lower().replace(' ','_');p=ROOT/slug;p.mkdir(exist_ok=True)
    (p/'__init__.py').touch()
    (p/(slug+'.py')).write_text('from rehab.equipment_models import EquipmentDocument\n\n\nclass '+name.replace(' ','')+'(EquipmentDocument):\n    pass\n',encoding='utf-8')
    value=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',track_changes=1,allow_rename=0,
        autoname='hash',sort_field='creation',sort_order='DESC',field_order=[r['fieldname'] for r in fields],fields=fields,
        permissions=[dict(role=r,read=1,select=1) for r in ROLES])
    (p/(slug+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')

common=[field('resource','康复设备','Link','Rehab Resource',reqd=1,search_index=1,in_list_view=1),field('company','所属机构','Link','Company',reqd=1,search_index=1)]
write('Rehab Equipment Plan',common+[
    field('plan_title','巡检计划名称',reqd=1,in_list_view=1),field('status','状态','Select','Active\nRetired',in_list_view=1),
    field('first_due','首次应检日期','Date',reqd=1),field('interval_days','巡检间隔天数','Int',reqd=1),
    field('assigned_to','巡检责任人','Link','User',reqd=1),field('schema_json','巡检清单版本','Code','JSON',reqd=1),field('schema_digest','清单摘要',reqd=1),
    field('reference','巡检规范依据','Small Text',reqd=1),field('created_by','制定人','Link','User',reqd=1),field('created_at','制定时间','Datetime',reqd=1),
    field('retired_by','停用人','Link','User'),field('retired_at','停用时间','Datetime'),field('retirement_reason','停用原因','Small Text')])
write('Rehab Equipment Inspection',common+[
    field('inspection_plan','巡检计划','Link','Rehab Equipment Plan',reqd=1,search_index=1),field('performed_at','实际巡检时间','Datetime',reqd=1,in_list_view=1),
    field('performed_by','巡检人','Link','User',reqd=1),field('schema_snapshot','巡检清单快照','Code','JSON',reqd=1),field('schema_digest','清单摘要',reqd=1),
    field('answers_json','逐项检查结果','Code','JSON',reqd=1),field('result','巡检结论','Select','Passed\nFailed',reqd=1,in_list_view=1),
    field('notes','巡检说明','Small Text'),field('content_digest','记录摘要',reqd=1),field('request_key','巡检请求键',unique=1,hidden=1),field('request_payload_digest','巡检请求内容摘要',hidden=1)])
write('Rehab Equipment Hold',common+[
    field('hold_type','停用类型','Select','Fault\nInspection\nMaintenance\nAdministrative',reqd=1,in_list_view=1),
    field('status','状态','Select','Open\nReleased\nCancelled',reqd=1,in_list_view=1),field('starts_at','停用开始','Datetime',reqd=1),field('until_at','计划停用结束','Datetime'),
    field('reason','停用原因','Small Text',reqd=1),field('reported_by','登记人','Link','User',reqd=1),field('reported_at','登记时间','Datetime',reqd=1),
    field('inspection','关联不合格巡检','Link','Rehab Equipment Inspection',unique=1),field('released_by','关闭人','Link','User'),field('released_at','关闭时间','Datetime'),
    field('resolution','处理或取消说明','Small Text'),field('resolution_reference','修复复核依据','Small Text')])
write('Rehab Equipment Event',common+[
    field('entity_type','记录类型','Select','Rehab Equipment Plan\nRehab Equipment Inspection\nRehab Equipment Hold\nRehab Resource',reqd=1),
    field('entity_name','记录编号',reqd=1),field('action','操作',reqd=1,in_list_view=1),field('actor','操作人','Link','User',reqd=1),
    field('event_time','操作时间','Datetime',reqd=1),field('reason','说明','Small Text'),field('snapshot_json','操作快照','Code','JSON')])
