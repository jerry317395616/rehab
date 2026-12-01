"""Department-targeted internal screening notices without permission grants."""
from rehab.function_access import business_whitelist
from contextvars import ContextVar
import json
import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.screening_rules import canonical
from rehab.screening_sources import allowed

NOTICE='Rehab Screening Notice';MAX=1000
_write=ContextVar('rehab_screening_notice_write',default=False)

class RehabScreeningNotice(Document):
    def validate(self):
        if self.docstatus or not self.is_new() or not _write.get():
            frappe.throw('筛查通知只能由受控匹配流程追加。',frappe.PermissionError)
        outpatient=bool(self.outpatient_case)
        if outpatient==bool(self.screening_case) or outpatient!=bool(self.patient_encounter) or outpatient==bool(self.inpatient_record):
            frappe.throw('筛查通知须明确关联一种就诊及其筛查来源。')
        case=frappe.get_doc('Rehab Outpatient Screening Case' if outpatient else 'Rehab Screening Case',self.outpatient_case if outpatient else self.screening_case)
        source=case.patient_encounter if outpatient else case.inpatient_record
        if (case.rule,case.patient,case.company,source)!=(self.rule,self.patient,self.company,self.patient_encounter if outpatient else self.inpatient_record):
            frappe.throw('筛查通知与来源不一致。')
        try:
            source=json.loads(self.source_json)
            expected_encounter=self.patient_encounter if outpatient else self.inpatient_record
            actual_encounter=source.get('encounter') if outpatient else source.get('admission')
            if digest(source)!=self.source_digest or (source.get('patient'),source.get('company'),actual_encounter)!=(self.patient,self.company,expected_encounter):
                raise ValueError('筛查输入快照不一致。')
            if (source.get('vital') or {}).get('name')!=(self.source_vital or None):raise ValueError('体征来源不一致。')
        except (ValueError,TypeError,KeyError):frappe.throw('筛查通知输入快照不一致。')
        key=notice_key(case,self.recipient,self.source_digest,self.state)
        if self.notice_key!=key:frappe.throw('筛查通知去重键不一致。')
    def on_trash(self,*args,**kwargs):frappe.throw('筛查通知保留历史，不能删除。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash


def notice_key(case,recipient,source_digest,state):
    parts=[case.name,recipient,source_digest,state]
    return digest(['outpatient',*parts] if case.doctype=='Rehab Outpatient Screening Case' else parts)


def recipient_authorized(recipient,case,rule,source_vital=None):
    from rehab.referral_api import clinical_physician
    if not clinical_physician(recipient) or not allowed(json.loads(rule.content_json),recipient):return False
    outpatient=case.doctype=='Rehab Outpatient Screening Case'
    kind='Patient Encounter' if outpatient else 'Inpatient Record';name=case.patient_encounter if outpatient else case.inpatient_record
    for dt,link in (('Patient',case.patient),('Company',case.company),(kind,name)):
        if not _visible_link(dt,link,recipient):return False
    visit=frappe.get_doc(kind,name)
    if (visit.patient,visit.company)!=(case.patient,case.company) or not visit.medical_department or not _visible_link('Medical Department',visit.medical_department,recipient):return False
    if source_vital:
        if not _visible_link('Vital Signs',source_vital,recipient):return False
        vital=frappe.get_doc('Vital Signs',source_vital);linked=vital.encounter if outpatient else vital.inpatient_record
        if (vital.patient,vital.company,linked)!=(case.patient,case.company,name):return False
    return True

def dispatch(case,rule,current):
    """Persist each configured attempt. A notice is visible only while source access remains valid."""
    value=json.loads(rule.content_json);source=current['source'];department=source.get('department')
    for route in value.get('department_routes',[]):
        if route['department']!=department:continue
        user=route['recipient'];vital=(source.get('vital') or {}).get('name')
        valid=recipient_authorized(user,case,rule,vital)
        state='Ready' if valid else 'Permission Blocked'
        key=notice_key(case,user,current['source_digest'],state)
        if frappe.db.exists(NOTICE,{'notice_key':key}):continue
        outpatient=case.doctype=='Rehab Outpatient Screening Case'
        link={'outpatient_case':case.name,'patient_encounter':case.patient_encounter} if outpatient else {'screening_case':case.name,'inpatient_record':case.inpatient_record}
        doc=frappe.get_doc(dict(doctype=NOTICE,**link,rule=rule.name,patient=case.patient,company=case.company,
            department=department,recipient=user,source_vital=vital,source_json=canonical(source),source_digest=current['source_digest'],state=state,recorded_at=now_datetime(),notice_key=key))
        token=_write.set(True)
        try:doc.insert(ignore_permissions=True)
        finally:_write.reset(token)
        if valid:frappe.publish_realtime('rehab_screening_department_notice',{},user=user,after_commit=True)


def counts(case):
    field='outpatient_case' if case.doctype=='Rehab Outpatient Screening Case' else 'screening_case'
    rows=frappe.get_all(NOTICE,filters={field:case.name},fields=['state'],limit_page_length=MAX+1)
    if len(rows)>MAX:frappe.throw('科室通知过多，请联系管理员核对。')
    return dict(ready=sum(x.state=='Ready' for x in rows),blocked=sum(x.state=='Permission Blocked' for x in rows))

@business_whitelist(methods=['POST'])
def get_my_notices(page=1):
    from rehab.referral_api import clinical_physician
    user=frappe.session.user
    if not clinical_physician(user):frappe.throw('仅具备临床医师资格的系统账号可查看科室通知。',frappe.PermissionError)
    try:page=int(page)
    except (ValueError,TypeError):frappe.throw('页码无效。')
    if not 1<=page<=10000:frappe.throw('页码无效。')
    names=frappe.get_all(NOTICE,filters={'recipient':user,'state':'Ready'},pluck='name',order_by='creation desc,name desc',limit_page_length=MAX+1)
    if len(names)>MAX:frappe.throw('通知候选超过完整核对范围，请联系管理员。')
    rows=[]
    for name in names:
        doc=frappe.get_doc(NOTICE,name);outpatient=bool(doc.outpatient_case)
        case=frappe.get_doc('Rehab Outpatient Screening Case' if outpatient else 'Rehab Screening Case',doc.outpatient_case if outpatient else doc.screening_case);rule=frappe.get_doc('Rehab Screening Rule',doc.rule)
        source=case.patient_encounter if outpatient else case.inpatient_record
        if (case.rule,case.patient,case.company,source)!=(doc.rule,doc.patient,doc.company,doc.patient_encounter if outpatient else doc.inpatient_record):continue
        if not recipient_authorized(user,case,rule,doc.source_vital):continue
        if not _visible_link('Medical Department',doc.department,user):continue
        value=json.loads(rule.content_json)
        if digest(value)!=rule.content_digest:frappe.throw('筛查规则内容摘要不一致，请联系管理员。')
        rows.append(dict(name=doc.name,patient=doc.patient,inpatient_record=doc.inpatient_record,patient_encounter=doc.patient_encounter,department=doc.department,
            recorded_at=str(doc.recorded_at),rule=rule.title,version=rule.version,risk=value['risk'],suggestion=value['suggestion'],has_snapshot=bool(doc.source_json)))
    return dict(rows=rows[(page-1)*20:page*20],page=page,has_more=len(rows)>page*20,
        notice='站内通知仅说明当时筛查匹配，临床资料可能已变化；请重新核对，不能视为接诊结论或已送达外部 HIS。')

@business_whitelist(methods=['POST'])
def get_notice(name):
    from rehab.referral_api import clinical_physician
    from rehab.screening_rules import text
    from rehab.protocol_api import checked
    user=frappe.session.user
    if not clinical_physician(user):frappe.throw('当前账号不能查看临床科室通知。',frappe.PermissionError)
    doc=frappe.get_doc(NOTICE,checked(text,name,'通知编号',140))
    if doc.recipient!=user or doc.state!='Ready':frappe.throw('无权查看此通知。',frappe.PermissionError)
    outpatient=bool(doc.outpatient_case)
    case=frappe.get_doc('Rehab Outpatient Screening Case' if outpatient else 'Rehab Screening Case',doc.outpatient_case if outpatient else doc.screening_case)
    rule=frappe.get_doc('Rehab Screening Rule',doc.rule)
    expected=doc.patient_encounter if outpatient else doc.inpatient_record
    linked=case.patient_encounter if outpatient else case.inpatient_record
    if (case.rule,case.patient,case.company,linked)!=(doc.rule,doc.patient,doc.company,expected) or not recipient_authorized(user,case,rule,doc.source_vital) or not _visible_link('Medical Department',doc.department,user):
        frappe.throw('无权读取通知的原始临床来源。',frappe.PermissionError)
    try:
        source=json.loads(doc.source_json)
        actual=source.get('encounter') if outpatient else source.get('admission')
        if digest(source)!=doc.source_digest or digest(json.loads(rule.content_json))!=rule.content_digest or (source.get('patient'),source.get('company'),actual,source.get('department'))!=(doc.patient,doc.company,expected,doc.department) or (source.get('vital') or {}).get('name')!=(doc.source_vital or None):raise ValueError()
    except (ValueError,TypeError):frappe.throw('通知快照或规则摘要不一致。')
    return dict(recorded_at=str(doc.recorded_at),rule=rule.title,version=rule.version,source=source,source_digest=doc.source_digest,
        notice='以下是匹配时的原始输入；当前病情可能已变化，须重新临床核对。')
