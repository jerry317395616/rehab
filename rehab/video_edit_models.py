"""Immutable timeline versions, claimed once and retained with real events."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import frappe
from frappe.model.document import Document
from frappe.utils import now_datetime,get_datetime
from rehab.video_edit_rules import EDIT,EVENT,normalize,STATES
from rehab.patient_portal_rules import canonical,digest
from rehab.followup_models import same

OPERATION=ContextVar('rehab_video_edit_operation',default=None)
SEAL=('company','project','work','title','version','version_key','base_edit','status','created_by','request_key','request_digest','content_digest','source_digest','queued_by','queued_at','started_at','finished_at','progress','cancel_requested','output_asset','output_ms','output_sha256','output_bytes','error_code','attempt_key','lease_until','reserved_output_key')
ERRORS=('','Unavailable','SourceChanged','AccessChanged','OutputTooLarge','Timeout','EncoderFailed','Interrupted')


@contextmanager
def operation(action):
    token=OPERATION.set(action)
    try:yield
    finally:OPERATION.reset(token)


def seal(d):return digest({k:str(d.get(k) or '') for k in SEAL})


def validate_record(d):
    value=normalize(d.content_json);source=json.loads(d.source_json)
    if canonical(value)!=d.content_json or digest(value)!=d.content_digest or canonical(source)!=d.source_json or digest(source)!=d.source_digest or d.state_digest!=seal(d):frappe.throw('视频版本内容、来源或状态摘要不一致。')
    if any(source.get(k)!=d.get(k) for k in ('company','project','work')) or value['title']!=d.title or d.version_key!=digest([d.work,d.version]):frappe.throw('视频版本身份与冻结来源不一致。')
    if d.status not in STATES or (d.error_code or '') not in ERRORS or not 0<=int(d.progress or 0)<=1000:frappe.throw('视频处理状态无效。')
    return value,source


class VideoEditDocument(Document):
    def guard(self,*args,**kwargs):
        if self.docstatus or OPERATION.get() not in ('create','queue','claim','progress','cancel','finish','recover','event'):frappe.throw('视频版本及处理事件只能通过视频剪辑工作台办理。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard

    def validate(self):
        self.guard();old=self.get_doc_before_save();action=OPERATION.get()
        if self.doctype==EVENT:
            if old or action!='event' or self.actor!=frappe.session.user or self.action not in ('Created','Queued','Started','CancelRequested','Ready','Failed','Cancelled','Recovered'):frappe.throw('视频事件只能记录实际操作并追加保留。')
            d=frappe.get_doc(EDIT,self.edit)
            if self.company!=d.company or self.work!=d.work or self.state_digest!=d.state_digest or self.content_digest!=d.content_digest:frappe.throw('视频事件与实际版本状态不一致。')
            return
        validate_record(self)
        if not self.version or self.version<1 or not self.request_key or not self.request_digest:frappe.throw('视频版本缺少服务器身份。')
        if not old:
            if action!='create' or self.status!='Draft' or self.created_by!=frappe.session.user or any(self.get(k) for k in ('queued_at','attempt_key','output_asset','started_at','finished_at','reserved_output_key')):frappe.throw('须从真实建立人的未排队视频版本开始。')
            if self.base_edit:
                base=frappe.get_doc(EDIT,self.base_edit)
                if (base.work,base.project,base.company)!=(self.work,self.project,self.company) or base.version>=self.version:frappe.throw('新视频版本须保留同一运营任务来源。')
            return
        mutable={
            'queue':{'status','queued_by','queued_at'},
            'claim':{'status','started_at','attempt_key','lease_until','reserved_output_key'},
            'progress':{'progress','lease_until'},
            'cancel':{'status','cancel_requested','finished_at'},
            'finish':{'status','progress','lease_until','finished_at','output_asset','output_ms','output_sha256','output_bytes','error_code'},
            'recover':{'status','lease_until','finished_at','error_code'},
        }.get(action)
        if mutable is None:frappe.throw('视频原始内容和事件不能覆盖。')
        same(self,old,mutable|{'state_digest'})
        if action=='queue' and (old.status!='Draft' or self.status!='Queued' or self.queued_by!=frappe.session.user or not self.queued_at):frappe.throw('只有未排队版本可按实际操作者开始导出。')
        if action=='claim' and (old.status!='Queued' or self.status!='Running' or not self.started_at or not self.attempt_key or not self.lease_until or not self.reserved_output_key):frappe.throw('视频须按一次有效领取处理。')
        if action=='progress' and (old.status!='Running' or self.status!='Running' or self.cancel_requested or not old.progress<=self.progress<=999 or not self.lease_until):frappe.throw('视频进度须来自仍有效的实际处理。')
        if action=='cancel':
            if old.status not in ('Draft','Queued','Running') or not self.cancel_requested or (self.status!='Running' if old.status=='Running' else self.status!='Cancelled'):frappe.throw('当前视频不能登记取消。')
        if action in ('finish','recover'):
            if old.status!='Running' or self.status not in ('Ready','Failed','Cancelled') or not self.finished_at or self.lease_until:frappe.throw('视频只能从已领取的实际处理结束。')
            if action=='recover' and (not old.lease_until or get_datetime(old.lease_until)>now_datetime() or self.status=='Ready'):frappe.throw('尚有有效处理依据的视频不能当作中断恢复。')
            if self.status=='Ready' and (old.cancel_requested or not self.output_asset or self.progress!=1000 or not self.output_ms or not self.output_sha256 or not self.output_bytes or self.error_code):frappe.throw('成片须经过完整验证且未被取消。')
            if self.status!='Ready' and any(self.get(k) for k in ('output_asset','output_ms','output_sha256','output_bytes')):frappe.throw('未成功处理不能保留可用成片。')

    def on_trash(self,*args,**kwargs):frappe.throw('视频版本及处理历史须保留，不能删除、重命名或作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
