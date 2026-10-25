"""Own administrative library records; no native fields, default policies or roles."""
from pathlib import Path
import json
R=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
def f(n,l,t='Data',o=None,**kw):return dict(fieldname=n,label=l,fieldtype=t,read_only=1,**({'options':o} if o else {}),**kw)
def write(name,fields):
    # These are literal, frozen evidence fields. Frappe's post-validation HTML
    # sanitizer otherwise changes stored headers after their digest validation.
    # They have no generic document roles and the dedicated UI uses textContent.
    for row in fields:
        if row['fieldname'] in {'title','jurisdiction','qualification_code','verification_reference','review_note','withdraw_reason','detail'}:row['ignore_xss_filter']=1
        if row['fieldname'] in {'title','jurisdiction'}:row['length']=300 if row['fieldname']=='title' else 200
    slug=name.lower().replace(' ','_');p=R/slug;p.mkdir(exist_ok=True)
    (p/'__init__.py').touch();(p/(slug+'.py')).write_text('from rehab.insurance_models import InsuranceDocument\n\nclass '+name.replace(' ','')+'(InsuranceDocument):\n    pass\n',encoding='utf-8')
    d=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',autoname='hash',track_changes=1,allow_rename=0,field_order=[r['fieldname'] for r in fields],fields=fields,permissions=[])
    (p/(slug+'.json')).write_text(json.dumps(d,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
common=[f('company','机构','Link','Company',reqd=1,search_index=1),f('status','状态','Select','Draft\nPending Review\nPublished\nRejected\nWithdrawn',reqd=1),f('created_by','登记人','Link','User',reqd=1),f('last_edited_by','最近修改人','Link','User',reqd=1),f('reviewer','指定独立审核人','Link','User'),f('submitted_at','提交审核时间','Datetime'),f('reviewed_by','实际审核人','Link','User'),f('reviewed_at','实际审核时间','Datetime'),f('review_note','实际审核或拒绝依据','Small Text'),f('withdraw_reason','停用依据','Small Text'),f('content_json','冻结配置','Code','JSON'),f('content_digest','配置摘要',hidden=1),f('source_json','原生来源快照','Code','JSON'),f('source_digest','来源摘要',hidden=1),f('request_key','原始请求键',unique=1,hidden=1),f('request_digest','请求内容摘要',hidden=1)]
write('Rehab Insurance Policy',[*common,f('payor','原生医保支付方','Link','Insurance Payor',reqd=1,search_index=1),f('jurisdiction','适用统筹地区',reqd=1,search_index=1),f('title','医保目录及规则版本名称',reqd=1),f('family','版本系列',reqd=1,search_index=1),f('version','系列版本','Int',reqd=1),f('version_key','版本唯一键',unique=1,hidden=1),f('valid_from','政策有效开始','Date',reqd=1),f('valid_to','政策有效结束','Date',reqd=1),f('review_due_on','院方复核日期','Date',reqd=1)])
credential=[dict(x,options='Draft\nPending Review\nVerified\nRejected\nWithdrawn') if x['fieldname']=='status' else x for x in common]
write('Rehab Insurance Credential',[*credential,f('practitioner','原生医务人员','Link','Healthcare Practitioner',reqd=1,search_index=1),f('qualification_code','院方资质类型标识',reqd=1,search_index=1),f('verification_reference','实际核验档案依据','Small Text',reqd=1),f('valid_from','核验资质有效开始','Date',reqd=1),f('valid_to','核验资质有效结束','Date',reqd=1)])
write('Rehab Insurance Event',[f('reference_doctype','原始记录类型','Link','DocType',reqd=1),f('reference_name','原始记录','Dynamic Link','reference_doctype',reqd=1,search_index=1),f('company','机构','Link','Company',reqd=1),f('actor','实际操作人','Link','User',reqd=1),f('event_time','操作时间','Datetime',reqd=1),f('action','实际操作',reqd=1),f('detail','实际依据','Small Text',reqd=1),f('content_digest','操作版本摘要',hidden=1)])
print('Three own administrative configuration types; generic document roles deliberately empty.')
