"""Own clinical gate administration and immutable receipts; no live defaults."""
from pathlib import Path
import json
ROOT=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
name='Rehab Insurance Enforcement';slug=name.lower().replace(' ','_');p=ROOT/slug;p.mkdir(exist_ok=True)
template=json.loads((ROOT/'rehab_funding_control/rehab_funding_control.json').read_text(encoding='utf-8'));template['name']=name
template['fields'].append(dict(fieldname='history_scope',label='实际来源覆盖范围',fieldtype='Select',options='LocalOnly',reqd=1,read_only=1,description='仅本系统；未接入HIS时不能宣称外部历史完整。'))
for field in template['fields']:
    if field.get('hidden'):field['reqd']=0
template['field_order'].insert(template['field_order'].index('family'),'history_scope');(p/'__init__.py').touch();(p/(slug+'.json')).write_text(json.dumps(template,ensure_ascii=False,indent=1)+'\n',encoding='utf-8');(p/(slug+'.py')).write_text('from rehab.funding_models import FundingDocument\n\nclass RehabInsuranceEnforcement(FundingDocument):\n    pass\n',encoding='utf-8')
def f(n,l,t='Data',o=None,**kw):
    # Frappe prohibits hidden mandatory fields without a literal default.
    # Real server identities have no defaults; the immutable model requires them.
    if kw.get('hidden'):kw['reqd']=0
    return dict(fieldname=n,label=l,fieldtype=t,read_only=1,**({'options':o} if o else {}),**kw)
common=[f('company','机构','Link','Company',reqd=1,search_index=1),f('patient','患者','Link','Patient',reqd=1,search_index=1),f('actor','实际操作人','Link','User',reqd=1,search_index=1),f('event_time','实际时间','Datetime',reqd=1),f('fingerprint','本次来源及操作身份',reqd=1,hidden=1)]
def write(name,fields):
    slug=name.lower().replace(' ','_');p=ROOT/slug;p.mkdir(exist_ok=True);(p/'__init__.py').touch();(p/(slug+'.py')).write_text('from rehab.insurance_action_models import InsuranceActionDocument\n\nclass '+name.replace(' ','')+'(InsuranceActionDocument):\n    pass\n',encoding='utf-8')
    d=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',autoname='hash',track_changes=1,allow_rename=0,field_order=[r['fieldname'] for r in fields],fields=fields,permissions=[]);(p/(slug+'.json')).write_text(json.dumps(d,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
request=[f('request_key','实际请求键',reqd=1,unique=1,hidden=1),f('request_digest','请求摘要',reqd=1,hidden=1)]
write('Rehab Insurance Action Check',[*common,*request,f('source_type','原生业务类型','Select','Rehab Order\nRehab Treatment Task\nTherapy Session\nSales Invoice\nRehab Clinical Record',reqd=1),f('source_name','本次业务身份',reqd=1),f('stage','核验环节','Select','Order\nSchedule\nExecution\nBilling',reqd=1),f('status','本次配置条件结果','Select','Pass\nRisk\nBlocked\nNotAssessed\nSelf Pay',reqd=1),f('control','独立机构启用版本','Link','Rehab Insurance Enforcement',reqd=1),f('payload_json','本次原始事实和结果','Code','JSON',reqd=1,hidden=1),f('payload_digest','回执摘要',reqd=1,hidden=1)])
write('Rehab Insurance Action Ack',[*common,*request,f('insurance_check','原提示级回执','Link','Rehab Insurance Action Check',reqd=1,search_index=1),f('reason','本人实际风险确认说明','Small Text',reqd=1,ignore_xss_filter=1),f('identity_key','每回执每实际人员唯一键',reqd=1,unique=1,hidden=1)])
write('Rehab Insurance Action Use',[*common,f('insurance_check','本次核验回执','Link','Rehab Insurance Action Check',reqd=1,search_index=1),f('acknowledgement','本人匹配的风险确认','Link','Rehab Insurance Action Ack'),f('source_type','实际业务类型','Link','DocType',reqd=1),f('source_name','实际业务记录','Dynamic Link','source_type',reqd=1,search_index=1),f('identity_key','本次事务操作唯一键',reqd=1,unique=1,hidden=1)])
print('One independent enforcement control and three own immutable clinical gate evidence types.')
