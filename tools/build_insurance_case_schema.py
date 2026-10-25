"""Two own applicability records; no upstream patient/policy fields are changed."""
from build_insurance_schema import f,write,common,R

version=[f('family','适用系列',reqd=1,search_index=1),f('version','系列版本','Int',reqd=1),f('version_key','版本唯一键',unique=1,hidden=1)]
interval=[f('valid_from','适用开始','Date',reqd=1),f('valid_to','适用结束','Date',reqd=1)]
write('Rehab Insurance Scope',[*common,*version,*interval,f('title','机构适用配置名称',reqd=1),f('review_due_on','院方复核日期','Date',reqd=1)])
case_common=[dict(x,options='Draft\nPending Review\nVerified\nRejected\nWithdrawn') if x['fieldname']=='status' else x for x in common]
write('Rehab Insurance Case',[*case_common,*version,*interval,f('patient','患者','Link','Patient',reqd=1,search_index=1),f('episode_type','原生就诊类型','Link','DocType',reqd=1),f('episode','原生就诊记录','Dynamic Link','episode_type',reqd=1,search_index=1),f('mode','院方资费分类','Select','Insured\nSelf Pay',reqd=1),f('jurisdiction','实际统筹地区',length=200),f('scope','机构适用配置','Link','Rehab Insurance Scope',reqd=1),f('insurance_policy','原生患者保单','Link','Patient Insurance Policy'),f('contract','原生支付方合同','Link','Insurance Payor Contract'),f('reference','实际分类及期间核对依据','Small Text',reqd=1,ignore_xss_filter=1)])
for name in ('Rehab Insurance Scope','Rehab Insurance Case'):
    slug=name.lower().replace(' ','_')
    (R/slug/(slug+'.py')).write_text('from rehab.insurance_case_models import ApplicabilityDocument\n\nclass '+name.replace(' ','')+'(ApplicabilityDocument):\n    pass\n',encoding='utf-8')
