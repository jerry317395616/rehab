"""Retained course documents; direct document/import writes cannot bypass workflows."""
import json
import frappe
from rehab.assessment_rules import digest
from rehab.care_masters import RetainedDocument
from rehab.care_rules import operation
from rehab.course_rules import evaluation_digest,node_definition,normalize_nodes,normalize_observations

COURSE_ACTIONS={'course_create','course_draft','course_activate','course_hold','course_release','course_complete','course_terminate'}
EVALUATION_ACTIONS={'evaluation_create','evaluation_save','evaluation_submit','evaluation_cancel'}


def _deny():frappe.throw('请通过康复疗程工作台执行操作。',frappe.PermissionError)


class CourseDocument(RetainedDocument):
    def before_insert(self):
        if operation()!='course_create':_deny()
    def before_validate(self):
        if operation() not in COURSE_ACTIONS:_deny()
    def validate(self):
        action=operation();old=self.get_doc_before_save()
        if action not in COURSE_ACTIONS or self.docstatus:_deny()
        if self.is_new():
            if action!='course_create' or self.status!='Draft' or self.created_by!=frappe.session.user:_deny()
        else:
            if not old or old.status in ('Completed','Terminated'):frappe.throw('已关闭疗程已冻结，不能改写。')
            for key in ('rehab_order','patient','patient_name','company','department','therapy_type','care_setting','created_by','request_key','request_payload_digest'):
                if self.get(key)!=old.get(key):frappe.throw('疗程身份不能改写。')
            if old.status!='Draft':
                for key in ('baseline_completed_count','session_count','continuation_reason','clinical_reference','order_digest','policy_snapshot','policy_digest','activated_by','activated_at','review_note'):
                    if self.get(key)!=old.get(key):frappe.throw('已启用疗程的节点及策略已冻结。')
                if [node_definition(r) for r in self.nodes]!=[node_definition(r) for r in old.nodes]:frappe.throw('已启用疗程的节点不能改写。')
            expected={'course_draft':'Draft','course_activate':'Active','course_hold':'Active','course_release':'Active',
                'course_complete':'Completed','course_terminate':'Terminated'}.get(action)
            if self.status!=expected:frappe.throw('疗程状态转换无效。')
            if action in ('course_hold','course_release') and old.status!='Active':frappe.throw('只能更新活动疗程的实际执行位置。')
        if self.status not in ('Draft','Active','Completed','Terminated'):frappe.throw('疗程状态无效。')
        if self.status=='Draft':
            try:normalized=normalize_nodes([node_definition(r) for r in self.nodes],self.session_count)
            except ValueError as error:frappe.throw(str(error))
            if normalized!=[node_definition(r) for r in self.nodes]:frappe.throw('疗程节点未规范保存。')
        elif self.status!='Terminated' or self.activated_at:
            if not self.policy_snapshot or digest(json.loads(self.policy_snapshot))!=self.policy_digest:frappe.throw('疗程策略摘要无效。')
        if self.status in ('Active','Completed') and (not self.activated_at or not self.activated_by):frappe.throw('活动疗程须保留临床审核人与时间。')
        if self.status in ('Completed','Terminated') and (not self.closed_at or not self.closed_by or not self.close_reason):frappe.throw('疗程关闭须保留人员、时间和说明。')


class EvaluationDocument(RetainedDocument):
    def before_insert(self):
        if operation()!='evaluation_create':_deny()
    def before_validate(self):
        if operation() not in EVALUATION_ACTIONS:_deny()
    def validate(self):
        action=operation();old=self.get_doc_before_save()
        if action not in EVALUATION_ACTIONS:_deny()
        if self.is_new():
            if action!='evaluation_create' or self.docstatus or self.status!='Draft' or self.recorded_by!=frappe.session.user:_deny()
        else:
            if not old or old.status!='Draft' or old.docstatus:frappe.throw('已归档或取消的节点评估不能改写。',frappe.PermissionError)
            for key in ('care_course','node_key','patient','company','recorded_by','node_snapshot','signature_status'):
                if self.get(key)!=old.get(key):frappe.throw('节点评估身份及节点快照不能改写。')
            if action in ('evaluation_save','evaluation_submit') and self.recorded_by!=frappe.session.user:_deny()
            expected={'evaluation_save':('Draft',0),'evaluation_submit':('Submitted',1),'evaluation_cancel':('Cancelled',0)}.get(action)
            if expected!=(self.status,self.docstatus):frappe.throw('节点评估状态无效。')
            if action=='evaluation_cancel':
                for key in ('observations_json','observed_at','assessment_task','assessment_snapshot','clinical_summary','adverse_event','adverse_notes','submitted_at','content_digest'):
                    if self.get(key)!=old.get(key):frappe.throw('取消草稿不能改写已记录的临床内容。')
        if self.signature_status!='Not Connected':frappe.throw('多方签章尚未接通，不能伪造节点评估签章。')
        expected_key=None if self.status=='Cancelled' else digest([self.care_course,self.node_key])
        if (self.record_key or None)!=expected_key:frappe.throw('节点评估唯一键无效。')
        try:
            values=json.loads(self.observations_json);node=json.loads(self.node_snapshot)
            normalized=normalize_observations(values,node,complete=action=='evaluation_submit')
        except ValueError as error:frappe.throw(str(error))
        if values!=normalized:frappe.throw('节点评估数据未规范保存。')
        if action=='evaluation_submit':
            if not self.observed_at or not self.submitted_at or not self.clinical_summary or self.adverse_event not in ('No','Yes') or (self.adverse_event=='Yes' and not self.adverse_notes):
                frappe.throw('提交前须填写观察时间、疗效结论及不良事件情况。')
            if self.content_digest!=evaluation_digest(self):frappe.throw('节点评估归档摘要无效。')
        if action=='evaluation_cancel' and (not self.cancel_reason or self.cancelled_by!=frappe.session.user or not self.cancelled_at):frappe.throw('取消评估须保留人员、时间和原因。')
    def before_update_after_submit(self):frappe.throw('已归档节点评估已冻结。',frappe.PermissionError)
    def before_cancel(self):frappe.throw('已归档节点评估不能直接作废。',frappe.PermissionError)


class CourseEventDocument(RetainedDocument):
    def before_insert(self):
        if operation()!='course_event':_deny()
    def validate(self):
        if operation()!='course_event' or not self.is_new():_deny()
        if self.actor!=frappe.session.user or not self.event_time:_deny()


class CourseNodeDocument(RetainedDocument):
    def validate(self):_deny()
