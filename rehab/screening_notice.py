"""Department-targeted internal screening notices without permission grants."""
from contextvars import ContextVar
import json
import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.screening_sources import allowed

NOTICE='Rehab Screening Notice';MAX=1000
_write=ContextVar('rehab_screening_notice_write',default=False)

class RehabScreeningNotice(Document):
    def validate(self):
        if self.docstatus or not self.is_new() or not _write.get():
            frappe.throw('筛查通知只能由受控匹配流程追加。',frappe.PermissionError)
        case=frappe.get_doc('Rehab Screening Case',self.screening_case)
        if (case.rule,case.patient,case.company,case.inpatient_record)!=(self.rule,self.patient,self.company,self.inpatient_record):
            frappe.throw('筛查通知与来源不一致。')
        if self.notice_key!=digest([self.screening_case,self.recipient,self.source_digest,self.state]):
            frappe.throw('筛查通知去重键不一致。')
    def on_trash(self,*args,**kwargs):frappe.throw('筛查通知保留历史，不能删除。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash


def recipient_authorized(recipient,case,rule,source_vital=None):
    from rehab.referral_api import clinical_physician
    if not clinical_physician(recipient) or not allowed(json.loads(rule.content_json),recipient):return False
    for dt,name in (('Patient',case.patient),('Company',case.company),('Inpatient Record',case.inpatient_record)):
        if not _visible_link(dt,name,recipient):return False
    ip=frappe.get_doc('Inpatient Record',case.inpatient_record)
    if (ip.patient,ip.company)!=(case.patient,case.company) or not ip.medical_department or not _visible_link('Medical Department',ip.medical_department,recipient):return False
    if source_vital:
        if not _visible_link('Vital Signs',source_vital,recipient):return False
        vital=frappe.get_doc('Vital Signs',source_vital)
        if (vital.patient,vital.company,vital.inpatient_record)!=(case.patient,case.company,case.inpatient_record):return False
    return True


def dispatch(case,rule,current):
    """Persist each configured attempt. A notice is visible only while source access remains valid."""
    value=json.loads(rule.content_json);source=current['source'];department=source.get('department')
    for route in value.get('department_routes',[]):
        if route['department']!=department:continue
        user=route['recipient'];vital=(source.get('vital') or {}).get('name')
        valid=recipient_authorized(user,case,rule,vital)
        state='Ready' if valid else 'Permission Blocked'
        key=digest([case.name,user,current['source_digest'],state])
        if frappe.db.exists(NOTICE,{'notice_key':key}):continue
        doc=frappe.get_doc(dict(doctype=NOTICE,screening_case=case.name,rule=rule.name,patient=case.patient,company=case.company,
            inpatient_record=case.inpatient_record,department=department,recipient=user,source_vital=vital,
            source_digest=current['source_digest'],state=state,recorded_at=now_datetime(),notice_key=key))
        token=_write.set(True)
        try:doc.insert(ignore_permissions=True)
        finally:_write.reset(token)
        if valid:frappe.publish_realtime('rehab_screening_department_notice',{},user=user,after_commit=True)


def counts(case):
    rows=frappe.get_all(NOTICE,filters={'screening_case':case.name},fields=['state'],limit_page_length=MAX+1)
    if len(rows)>MAX:frappe.throw('科室通知过多，请联系管理员核对。')
    return dict(ready=sum(x.state=='Ready' for x in rows),blocked=sum(x.state=='Permission Blocked' for x in rows))

@frappe.whitelist(methods=['POST'])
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
        doc=frappe.get_doc(NOTICE,name);case=frappe.get_doc('Rehab Screening Case',doc.screening_case);rule=frappe.get_doc('Rehab Screening Rule',doc.rule)
        if (case.rule,case.patient,case.company,case.inpatient_record)!=(doc.rule,doc.patient,doc.company,doc.inpatient_record):continue
        if not recipient_authorized(user,case,rule,doc.source_vital):continue
        if not _visible_link('Medical Department',doc.department,user):continue
        value=json.loads(rule.content_json)
        if digest(value)!=rule.content_digest:frappe.throw('筛查规则内容摘要不一致，请联系管理员。')
        rows.append(dict(name=doc.name,patient=doc.patient,inpatient_record=doc.inpatient_record,department=doc.department,
            recorded_at=str(doc.recorded_at),rule=rule.title,version=rule.version,risk=value['risk'],suggestion=value['suggestion']))
    return dict(rows=rows[(page-1)*20:page*20],page=page,has_more=len(rows)>page*20,
        notice='站内通知仅说明当时筛查匹配，临床资料可能已变化；请重新核对，不能视为接诊结论或已送达外部 HIS。')
