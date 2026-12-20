"""Patient portal contracts; no patient identity is inferred from a supplied ID."""
from datetime import date
from email.headerregistry import Address
from email.errors import MessageError
import hashlib,json,re

ROLE='Rehab Patient Portal'
ACCESS='Rehab Patient Access'
EVENT='Rehab Patient Access Event'
MESSAGE='Rehab Patient Message'
CHANGE='Rehab Patient Contact Change'
DOCTYPES=(ACCESS,EVENT,MESSAGE,CHANGE)
POLICY={
 'version':'rehab-patient-consent-v1',
 'title':'康复患者服务授权',
 'text':'本人确认医院已核对当前账号与本人患者档案的关联，同意在本授权机构内通过康复患者服务查看本人的计划、待办、治疗进度、评估和历史记录，并向指定康复团队留言、提出联系方式变更申请。医院工作人员按现有临床权限处理；留言不自动执行治疗、开药或收费。授权不包括家属代办或其他患者。本人可以随时撤回本入口的访问授权；撤回不删除依法留存的原始诊疗记录和既有沟通、申请及授权日志。',
 'scopes':['own_plans','own_tasks','own_progress','own_history','own_contact','care_team_messages'],
}
PATIENT_METHODS=frozenset('rehab.patient_portal_api.'+m for m in (
 'get_portal','accept_consent','revoke_access','get_dashboard','get_timeline','get_assessment_detail','get_assessment_comparison','get_treatment_history_detail','get_followup_detail','get_messages','send_message',
 'get_contact_changes','request_contact_change','get_owned_contact_change_handles','cancel_contact_change'))
PUBLIC_METHODS=frozenset(('login','logout','web_logout','frappe.core.doctype.user.user.update_password',
 'rehab.knowledge_api.public_catalog','rehab.knowledge_api.public_article_detail','rehab.knowledge_api.media'))
PUBLIC_METHODS |= frozenset('rehab.live_public.'+m for m in ('catalog','course','playlist','segment'))
PATIENT_METHODS |= frozenset('rehab.patient_visit_api.'+m for m in ('preview_code','confirm_checkin','get_my_checkins'))
PATIENT_METHODS |= frozenset('rehab.arrival_pass_api.'+m for m in ('get_options','create_pass','get_state','cancel_pass'))
PATIENT_METHODS |= frozenset('rehab.patient_feedback_api.'+m for m in ('get_patient_forms','preview_feedback','submit_feedback','get_my_feedback','get_owned_feedback_handles','withdraw_feedback'))
PATIENT_METHODS |= frozenset('rehab.assistant_patient_api.'+m for m in ('get_options','search','create_session','get_sessions','get_session','ask','cancel','archive','feedback'))
PATIENT_METHODS |= frozenset('rehab.consent_patient_api.'+m for m in ('get_cases','get_case','capture_signature','get_owned_handles','withdraw'))
PATIENT_METHODS |= frozenset('rehab.patient_message_receipts.'+m for m in ('acknowledge','get_history'))
PATIENT_METHODS |= frozenset('rehab.treatment_v9_patient.'+m for m in ('get_portal','get_options','preview_delegation','create_delegation','revoke_delegation','create_pass','pass_state'))
PATIENT_METHODS |= frozenset('rehab.education_api.'+m for m in ('get_patient_portal','enroll','unenroll','get_patient_queue','open_patient_assignment','acknowledge','patient_media'))

PATIENT_METHODS |= frozenset('rehab.assessment_self.'+m for m in ('patient_home','patient_form','patient_save'))

def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(value):return hashlib.sha256(canonical(value).encode()).hexdigest()

def assessment_comparison_scope(value):
    if value not in ('Encounter','All') or not isinstance(value,str):raise ValueError('请选择同次就诊或全部已授权就诊。')
    return value

def assessment_episode(doc):
    """Keep missing historical association explicit; never group unlinked visits."""
    ip=doc.get('inpatient_record') or '';pe=doc.get('patient_encounter') or '';setting=doc.get('care_setting')
    if ip and pe or ip and setting not in ('Inpatient','Bedside') or pe and setting!='Outpatient':raise ValueError('评估就诊关联不一致，请联系医院核对。')
    return dict(kind='Inpatient' if ip else 'Outpatient' if pe else 'Unlinked',inpatient_record=ip,patient_encounter=pe)

def assessment_comparison_filters(context,name,scope):
    assessment_comparison_scope(scope)
    if scope=='All':return {}
    if context['kind']=='Unlinked':return {'name':name}
    return {'inpatient_record':context['inpatient_record'] or ['is','not set'],'patient_encounter':context['patient_encounter'] or ['is','not set']}
def text(value,label,maximum=140,blank=False):
    if not isinstance(value,str) or len(value)>maximum or '\x00' in value or (not blank and not value.strip()):raise ValueError(label+'无效。')
    return value.strip()
def consent(value):
    if type(value) is not bool or value is not True:raise ValueError('须由患者本人明确勾选同意。')
    return True
def expiry(value,today):
    try:d=date.fromisoformat(value);now=date.fromisoformat(str(today))
    except (ValueError,TypeError):raise ValueError('授权有效期须为明确日期。') from None
    if d<now or (d-now).days>366:raise ValueError('授权有效期须为今天起366天内的日期。')
    return d.isoformat()
def phone(value,label):
    value=text(value,label,30,True)
    if value and (not re.fullmatch(r'[+()0-9 -]{3,30}',value) or len(re.sub(r'\D','',value))<3):raise ValueError(label+'格式无效。')
    return value
def contact_change(value):
    if isinstance(value,str):value=json.loads(value)
    if not isinstance(value,dict):raise ValueError('联系方式申请格式无效。')
    v2=value.get('schema')=='rehab-patient-contact-v2'
    if set(value)!=({'mobile','phone','reason','schema','email'} if v2 else {'mobile','phone','reason'}):raise ValueError('仅支持患者档案的手机、电话、邮箱及变更说明。')
    out=dict(mobile=phone(value['mobile'],'手机'),phone=phone(value['phone'],'电话'),reason=text(value['reason'],'变更说明',1000))
    if v2:
        email=text(value['email'],'邮箱',140,True)
        if email:
            try:
                address=Address(addr_spec=email)
                if not address.username or not address.domain or address.addr_spec!=email:raise ValueError()
            except (ValueError,TypeError,IndexError,MessageError):raise ValueError('邮箱格式无效。') from None
        out.update(schema='rehab-patient-contact-v2',email=email)
    return out

def contact_fields(content):
    return {'mobile','phone'}|({'email'} if content.get('schema')=='rehab-patient-contact-v2' else set())
def contact_feedback(action,value):
    """A separate, explicitly patient-facing note; never expose internal review evidence."""
    if action not in ('apply','reject'):raise ValueError('申请处理动作无效。')
    value=text(value,'给患者的处理说明',1000,True)
    if action=='apply' and value:raise ValueError('采纳申请不支持填写未采纳说明。')
    return value

def page(value):
    if type(value) is bool:raise ValueError('页码无效。')
    try:n=int(value)
    except (ValueError,TypeError):raise ValueError('页码无效。') from None
    if str(n)!=str(value) or not 1<=n<=10000:raise ValueError('页码无效。')
    return n
def allowed_request(path,cmd=''):
    """Used after session AND API-token authentication; deny generic document APIs."""
    if not isinstance(path,str) or not isinstance(cmd,str):return False
    method_path=re.fullmatch(r'/api/(?:v[12]/)?method/([^/]+)/?',path)
    if path.startswith('/api/') and not method_path:return False
    routed=method_path[1] if method_path else ''
    if cmd and routed and cmd!=routed:return False
    method=cmd or routed
    if method:return method in PATIENT_METHODS|PUBLIC_METHODS
    return path in ('/','/login','/logout','/update-password','/rehab-patient','/rehab-education','/rehab-live','/rehab/my-visit','/rehab/my-education') or path.startswith(('/assets/','/files/'))


def own_followup_answers(doc, task_name, plan_name):
    """Verify the immutable contact before exposing only the patient's own answers."""
    from rehab.followup_rules import questions, record, record_digest
    try:
        if doc.get('status') != 'Submitted' or not doc.get('submitted_at') or record_digest(doc) != doc.get('content_digest'):
            raise ValueError('随访归档内容不一致。')
        snapshot = json.loads(doc.get('task_snapshot'))
        if not isinstance(snapshot, dict) or snapshot.get('task') != task_name or snapshot.get('plan') != plan_name:
            raise ValueError('随访节点来源不一致。')
        schema = questions(snapshot['questions'])
        value = record(doc.get('record_json'), schema, complete=True)
        if doc.get('outcome') != value['outcome']:
            raise ValueError('随访联系结果不一致。')
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError('随访归档内容或来源异常，请联系医院核对。') from None
    if value['outcome'] != 'Completed' or value['respondent'] != 'Patient' or value['identity_confirmed'] is not True:
        return None
    return dict(performed_at=value['performed_at'], submitted_at=str(doc.get('submitted_at')),
                answers=[dict(question=row['label'], kind=row['kind'], answer=value['answers'][row['key']]) for row in schema])


def received_days(value):
    if isinstance(value,bool):raise ValueError('查询天数须为1至30的整数。')
    try:n=int(value)
    except (TypeError,ValueError):raise ValueError('查询天数须为1至30的整数。') from None
    if str(n)!=str(value) or not 1<=n<=30:raise ValueError('查询天数须为1至30的整数。')
    return n
