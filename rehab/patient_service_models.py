"""Retained administrative facts, with no generic document mutation path."""
import json
import frappe
from frappe.model.document import Document
from rehab.followup_models import same
from rehab.screening_rules import operation
from rehab.patient_service_rules import (CODE, CHECKIN, FORM, RESPONSE, EVENT, VISIT_POLICY,
    FEEDBACK_POLICY, canonical, digest, normalize_form, answers, make_code, code_hash)


class PatientServiceDocument(Document):
    def guard(self):
        if self.docstatus or operation() != 'patient-service-actions':
            frappe.throw('请通过患者签到与服务评价入口操作，原始记录不能直接改写。', frappe.PermissionError)
    before_insert = guard
    before_validate = guard

    def validate(self):
        self.guard(); old = self.get_doc_before_save()
        if self.doctype == EVENT:
            if old or self.actor != frappe.session.user or self.reference_doctype not in (CODE, CHECKIN, FORM, RESPONSE):
                frappe.throw('患者服务事件仅可按实际操作追加。')
            parent = frappe.get_doc(self.reference_doctype, self.reference_name)
            if parent.company != self.company or (parent.get('patient') or '') != (self.patient or ''):
                frappe.throw('事件与原始机构、患者不一致。')
            return
        if self.doctype == FORM:
            content = normalize_form(self.content_json)
            if canonical(content) != self.content_json or digest(content) != self.content_digest or content['title'] != self.title or content['review_due_on'] != str(self.review_due_on):
                frappe.throw('问卷内容与版本摘要不一致。')
            if self.version_key != digest([self.family, self.version]):
                frappe.throw('问卷版本键不一致。')
            if not old:
                if self.status != 'Draft' or self.created_by != frappe.session.user or self.published_at:
                    frappe.throw('评价问卷须从医院草稿建立。')
            else:
                mutable = {'status', 'published_by', 'published_at', 'withdraw_reason'}
                if old.status == 'Draft':
                    mutable |= {'content_json', 'content_digest', 'title', 'review_due_on', 'last_edited_by'}
                same(self, old, mutable)
                allowed = {'Draft': {'Draft', 'Published'}, 'Published': {'Superseded', 'Withdrawn'}, 'Superseded': {'Withdrawn'}}
                if self.status not in allowed.get(old.status, set()):
                    frappe.throw('问卷状态转换无效。')
            if self.status in ('Published', 'Superseded') and not all((self.published_by, self.published_at)):
                frappe.throw('发布问卷须记录实际发布人和时间。')
            if self.status == 'Withdrawn' and not self.withdraw_reason:
                frappe.throw('撤回问卷须填写说明。')
            return
        parent = frappe.get_doc('Rehab Patient Access', self.access)
        if (self.patient, self.company) != (parent.patient, parent.company):
            frappe.throw('患者服务记录与本人授权不一致。')
        source = json.loads(self.source_json)
        if canonical(source) != self.source_json or digest(source) != self.source_digest:
            frappe.throw('服务来源快照摘要不一致。')
        if self.doctype == CODE:
            if self.treatment_task != source['task']['name'] or self.patient != source['task']['patient'] or self.company != source['task']['company']:
                frappe.throw('就诊码与治疗安排不一致。')
            binding = [frappe.local.site, self.access, self.treatment_task, str(self.issued_at), str(self.expires_at), self.source_digest]
            if (not old or self.status == 'Redeemed') and code_hash(make_code(frappe.local.conf.get('encryption_key'), self.nonce, binding)) != self.token_hash:
                frappe.throw('就诊码签发摘要不一致。')
            if old:
                same(self, old, {'status', 'active_key'})
                if old.status != 'Issued' or self.status not in ('Redeemed', 'Cancelled', 'Expired'):
                    frappe.throw('就诊码仅可使用一次或终止。')
            elif self.status != 'Issued' or self.issued_by != frappe.session.user:
                frappe.throw('须由医院现场核对后签发就诊码。')
            expected = digest([self.access, self.treatment_task]) if self.status == 'Issued' else None
            if (self.active_key or None) != expected:
                frappe.throw('有效就诊码键不一致。')
            return
        if self.doctype == CHECKIN:
            if self.get('kiosk_pass'):
                from rehab.kiosk_models import validate_checkin
                validate_checkin(self,old)
                return
            if self.get('kiosk_station') or self.get('processed_by') or self.get('patient_consented_at'):
                frappe.throw('医院就诊码签到不能混入终端代办来源。')
        policy = VISIT_POLICY if self.doctype == CHECKIN else FEEDBACK_POLICY
        if self.policy_json != canonical(policy) or self.policy_digest != digest(policy):
            frappe.throw('本次本人同意文本摘要不一致。')
        if self.doctype == CHECKIN:
            code = frappe.get_doc(CODE, self.visit_code)
            if code.source_digest != self.source_digest or (self.access, self.treatment_task) != (code.access, code.treatment_task):
                frappe.throw('签到必须对应原始就诊码。')
            if old:
                same(self, old, {'status', 'service_key', 'voided_by', 'voided_at', 'void_reason'})
                if old.status != 'Confirmed' or self.status != 'Voided' or not all((self.voided_by, self.voided_at, self.void_reason)):
                    frappe.throw('签到仅可留痕作废，不能改写。')
            elif self.status != 'Confirmed' or self.confirmed_by != frappe.session.user or self.confirmed_by != parent.portal_user:
                frappe.throw('签到须由当前授权的患者本人确认。')
            expected = digest([self.patient, self.company, self.treatment_task]) if self.status == 'Confirmed' else None
            if (self.service_key or None) != expected:
                frappe.throw('有效签到唯一键不一致。')
            return
        form = normalize_form(self.form_json); answer = answers(form, self.answers_json)
        if (self.form_json != canonical(form) or self.form_digest != digest(form)
                or self.answers_json != canonical(answer) or self.answers_digest != digest(answer)):
            frappe.throw('实际评价或问卷冻结摘要不一致。')
        original = frappe.get_doc(FORM, self.feedback_form)
        if original.company != self.company or original.family != self.form_family or original.content_digest != self.form_digest:
            frappe.throw('评价的实际问卷版本不一致。')
        if (self.response_key != digest([self.patient, self.company, self.therapy_session, self.form_family])
                or self.therapy_session != source['name'] or self.patient != source['patient']
                or self.company != source['company'] or source['docstatus'] != '1'):
            frappe.throw('评价与本人实际服务不一致。')
        if old:
            same(self, old, {'status', 'withdrawn_at', 'withdraw_reason', 'case_status'})
            if self.status != old.status:
                if old.status != 'Submitted' or self.status != 'Withdrawn' or not self.withdrawn_at or not self.withdraw_reason or self.case_status != old.case_status:
                    frappe.throw('本人评价仅可留痕撤回后续使用。')
            elif self.status != 'Submitted' or (old.case_status, self.case_status) not in (('Open', 'Acknowledged'), ('Open', 'Closed'), ('Acknowledged', 'Closed')):
                frappe.throw('医院仅可登记评价处理进度。')
        elif self.status != 'Submitted' or self.case_status != 'Open' or self.submitted_by != parent.portal_user or self.submitted_by != frappe.session.user:
            frappe.throw('须由患者本人提交未改写的实际评价。')

    def on_trash(self, *args, **kw):
        frappe.throw('就诊签到、评价版本及事件须保留，不能删除、作废文档或重命名。', frappe.PermissionError)
    before_rename = on_trash
    before_cancel = on_trash
    before_discard = on_trash
