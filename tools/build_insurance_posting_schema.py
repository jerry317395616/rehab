"""Own immutable native posting receipts; no native JSON or roles are changed."""
from build_insurance_schema import f,write,R
name='Rehab Insurance Posting'
write(name,[f('invoice','原生发票编号',reqd=1,search_index=1),f('coverage','共享原生保障单',reqd=1,search_index=1),f('company','机构','Link','Company',reqd=1),f('patient','患者','Link','Patient',reqd=1),f('action','原生过账动作','Select','Submit\nCancel',reqd=1),f('actor','实际过账人','Link','User',reqd=1),f('posted_at','核对完成时间','Datetime',reqd=1),f('posting_key','发票动作唯一键',reqd=1,unique=1,hidden=1),f('payload_json','冻结过账核对依据','Code','JSON',reqd=1),f('payload_digest','冻结依据摘要',reqd=1,hidden=1)])
slug=name.lower().replace(' ','_');(R/slug/(slug+'.py')).write_text('from rehab.insurance_posting_models import PostingDocument\n\nclass RehabInsurancePosting(PostingDocument):\n    pass\n',encoding='utf-8')
