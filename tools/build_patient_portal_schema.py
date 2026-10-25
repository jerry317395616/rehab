from pathlib import Path
import json
R=Path(__file__).resolve().parents[1]/'rehab/rehab/doctype'
from_types=('Rehab Patient Access','Rehab Patient Access Event','Rehab Patient Message','Rehab Patient Contact Change')
def f(n,label,kind='Data',options=None,**kw):return dict(fieldname=n,label=label,fieldtype=kind,read_only=1,**({'options':options} if options else {}),**kw)
def write(name,fields,roles):
    slug=name.lower().replace(' ','_');p=R/slug;p.mkdir(exist_ok=True);(p/'__init__.py').touch()
    (p/(slug+'.py')).write_text('from rehab.patient_portal_models import PatientPortalDocument\n\nclass '+name.replace(' ','')+'(PatientPortalDocument):\n    pass\n',encoding='utf-8')
    obj=dict(doctype='DocType',name=name,module='Rehab',custom=0,engine='InnoDB',autoname='hash',track_changes=1,allow_rename=0,field_order=[x['fieldname'] for x in fields],fields=fields,permissions=[dict(role=r,read=1,select=1) for r in roles])
    (p/(slug+'.json')).write_text(json.dumps(obj,ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
common=[f('access','患者服务授权','Link','Rehab Patient Access',reqd=1,search_index=1),f('patient','患者','Link','Patient',reqd=1,search_index=1),f('company','机构','Link','Company',reqd=1,search_index=1)]
requests=[f('request_key','请求唯一键',unique=1,hidden=1),f('request_digest','请求摘要',hidden=1)]
write(from_types[0],[f('patient','患者','Link','Patient',reqd=1,search_index=1),f('company','机构','Link','Company',reqd=1,search_index=1),f('portal_user','患者本人门户账号','Link','User',reqd=1,search_index=1),f('care_contact','指定康复团队联系人','Link','User',reqd=1),f('expires_on','访问有效期','Date',reqd=1),f('status','授权状态','Select','Pending Consent\nActive\nRevoked',reqd=1,search_index=1),f('granted_by','身份核对及授权人','Link','User',reqd=1),f('granted_at','授权登记时间','Datetime',reqd=1),f('identity_reference','本人身份核对记录依据','Code'),f('consent_json','患者同意文本固定版','Code','JSON',hidden=1),f('consent_digest','同意文本摘要',hidden=1),f('consented_at','本人同意时间','Datetime'),f('revoked_by','撤回人','Link','User'),f('revoked_at','撤回时间','Datetime'),f('revoke_reason','撤回说明','Small Text'),f('active_key','机构内账号有效授权键',unique=1,hidden=1),*requests],('Rehab Manager','Rehab Auditor'))
write(from_types[1],[*common,f('actor','操作人','Link','User',reqd=1),f('action','操作',reqd=1),f('event_time','发生时间','Datetime',reqd=1),f('detail','说明','Code'),f('digest','当时摘要')],('Rehab Manager','Rehab Auditor'))
write(from_types[2],[*common,f('direction','发送方向','Select','Patient\nStaff',reqd=1),f('sender','实际发送人','Link','User',reqd=1),f('recipient','指定接收人','Link','User',reqd=1),f('sent_at','发送时间','Datetime',reqd=1,search_index=1),f('body','实际留言','Code',reqd=1),f('body_digest','内容摘要',hidden=1),*requests],('Rehab Manager','Rehab Physician','Rehab Nurse','Rehab Clinical Reviewer','Rehab Auditor'))
write(from_types[3],[*common,f('requested_by','申请人','Link','User',reqd=1),f('requested_at','申请时间','Datetime',reqd=1),f('status','状态','Select','Submitted\nApplied\nRejected\nCancelled',reqd=1,search_index=1),f('content_json','患者联系方式变更申请','Code','JSON'),f('content_digest','申请摘要',hidden=1),f('patient_modified','申请时患者版本','Datetime',reqd=1),f('reviewed_by','核对处理人','Link','User'),f('reviewed_at','处理时间','Datetime'),f('review_note','处理依据','Code'),*requests],('Rehab Manager','Rehab Physician','Rehab Nurse','Rehab Clinical Reviewer','Rehab Auditor'))
print('Four own patient-service doctypes; no patient raw-document permissions granted.')
