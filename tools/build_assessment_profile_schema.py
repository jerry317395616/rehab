from pathlib import Path
import json
R=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
def field(name,label,kind='Data',options=None,**kw):return dict(fieldname=name,label=label,fieldtype=kind,read_only=1,ignore_xss_filter=1,**({'options':options} if options else {}),**kw)
def write(name,fields):
 slug=name.lower().replace(' ','_');folder=R/slug;folder.mkdir(exist_ok=True);(folder/'__init__.py').touch()
 (folder/(slug+'.py')).write_text('from rehab.assessment_profile_models import AssessmentProfileDocument\n\nclass '+name.replace(' ','')+'(AssessmentProfileDocument):\n    pass\n',encoding='utf-8')
 value=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',autoname='hash',allow_rename=0,track_changes=1,field_order=[r['fieldname'] for r in fields],fields=fields,permissions=[])
 (folder/(slug+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
write('Rehab Assessment Profile',[
 field('template','原生评估量表','Link','Patient Assessment Template',reqd=1,search_index=1),field('title','评分规则名称',reqd=1,length=200),field('version','版本','Int',reqd=1),field('version_key','版本唯一标识',unique=1,hidden=1),
 field('status','状态','Select','Pending Review\nPublished\nRejected\nWithdrawn\nSuperseded',reqd=1),field('created_by','制定人','Link','User',reqd=1),field('reviewer','指定独立审核人','Link','User',reqd=1),field('reviewed_by','实际审核人','Link','User'),field('reviewed_at','审核时间','Datetime'),field('review_note','实际审核或停用依据','Small Text'),
 field('content_json','冻结评分定义','Code','JSON',reqd=1),field('content_digest','定义摘要',hidden=1),field('active_key','当前生效标识',hidden=1,unique=1),field('request_key','请求标识',hidden=1,unique=1),field('request_digest','请求内容摘要',hidden=1)])
write('Rehab Assessment Profile Event',[field('profile','原评分版本','Link','Rehab Assessment Profile',reqd=1,search_index=1),field('actor','实际操作人','Link','User',reqd=1),field('event_time','时间','Datetime',reqd=1),field('action','操作',reqd=1),field('reason','实际依据','Small Text',reqd=1),field('content_digest','定义摘要',hidden=1)])
for name,spec in [('Rehab Assessment Task',field('scoring_profile_json','派工时审核评分版本','Code','JSON',hidden=1,no_copy=1)),('Rehab Assessment Score',field('allowed_scores_json','派工时有效分值及说明','Code','JSON',hidden=1,no_copy=1))]:
 slug=name.lower().replace(' ','_');p=R/slug/(slug+'.json');value=json.loads(p.read_text(encoding='utf-8'));existing={r['fieldname'] for r in value['fields']}
 if spec['fieldname'] not in existing:value['fields'].append(spec);value['field_order'].append(spec['fieldname']);p.write_text(json.dumps(value,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
print('Two governed library records and two optional immutable task snapshot fields; no clinical content or user roles')
