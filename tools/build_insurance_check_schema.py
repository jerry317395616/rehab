"""Own immutable check/ack records. No clinical permission or policy defaults."""
from pathlib import Path
import json
ROOT=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
def f(n,l,t='Data',o=None,**kw):return dict(fieldname=n,label=l,fieldtype=t,read_only=1,**({'options':o} if o else {}),**kw)
common=[f('company','机构','Link','Company',reqd=1,search_index=1),f('patient','患者','Link','Patient',reqd=1,search_index=1),f('fingerprint','当前依据身份',reqd=1,hidden=1),f('request_key','实际请求键',reqd=1,unique=1,hidden=1),f('request_digest','请求摘要',reqd=1,hidden=1)]
def write(name,fields):
    slug=name.lower().replace(' ','_');p=ROOT/slug;p.mkdir(exist_ok=True);(p/'__init__.py').touch()
    (p/(slug+'.py')).write_text('from rehab.insurance_check_models import InsuranceCheckDocument\n\nclass '+name.replace(' ','')+'(InsuranceCheckDocument):\n    pass\n',encoding='utf-8')
    d=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',autoname='hash',track_changes=1,allow_rename=0,field_order=[r['fieldname'] for r in fields],fields=fields,permissions=[])
    (p/(slug+'.json')).write_text(json.dumps(d,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
write('Rehab Insurance Check',[*common,f('history_record','完整原生历史','Link','Rehab Insurance History',reqd=1,search_index=1),f('source_kind','实际来源类型','Select','task\nsession\ninvoice',reqd=1),f('source_name','实际来源编号',reqd=1),f('stage','实际核验环节','Select','Schedule\nExecution\nBilling',reqd=1),f('status','本次核验结果','Select','Pass\nRisk\nBlocked\nNotAssessed',reqd=1),f('checked_by','实际核验人','Link','User',reqd=1),f('checked_at','实际核验时间','Datetime',reqd=1),f('payload_json','封存规则事实和逐条结果','Code','JSON',reqd=1,hidden=1),f('payload_digest','回执摘要',reqd=1,hidden=1),f('evidence_json','完整原始证据','Code','JSON',reqd=1,hidden=1),f('evidence_digest','证据摘要',reqd=1,hidden=1)])
write('Rehab Insurance Check Ack',[*common,f('insurance_check','原始提示回执','Link','Rehab Insurance Check',reqd=1,search_index=1),f('confirmed_by','实际确认人','Link','User',reqd=1),f('confirmed_at','实际确认时间','Datetime',reqd=1),f('reason','已阅读风险的实际说明','Small Text',reqd=1,ignore_xss_filter=1),f('identity_key','每回执每确认人唯一键',reqd=1,unique=1,hidden=1)])
print('Created two immutable own evidence DocTypes; generic permissions empty.')
