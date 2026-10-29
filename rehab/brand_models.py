"""Immutable design versions and atomic, provenance-bound export registration."""
from contextvars import ContextVar
from contextlib import contextmanager
import json
import frappe
from frappe.model.document import Document
from rehab.brand_rules import DESIGN,EVENT,OUTPUT,normalize,output_slots
from rehab.patient_portal_rules import canonical,digest
from rehab.followup_models import same

OPERATION=ContextVar('rehab_brand_operation',default=None)
GENERATED=ContextVar('rehab_brand_generated',default=None)
SEAL=('company','project','work','title','version','version_key','base_design','created_by','content_digest','source_digest','request_key','request_digest','status','exported_by','exported_at','output_digest','storage_seed')

@contextmanager
def operation(action):
    token=OPERATION.set(action)
    try:yield
    finally:OPERATION.reset(token)

def seal(d):return digest({k:str(d.get(k) or '') for k in SEAL})

def validate_record(d):
    value=normalize(d.content_json);source=json.loads(d.source_json);outputs=json.loads(d.outputs_json)
    if not isinstance(d.storage_seed,str) or not __import__('re').fullmatch('[a-f0-9]{32}',d.storage_seed):frappe.throw('设计缺少服务器私有存储身份。')
    if canonical(value)!=d.content_json or digest(value)!=d.content_digest or canonical(source)!=d.source_json or digest(source)!=d.source_digest or canonical(outputs)!=d.outputs_json or digest(outputs)!=d.output_digest or seal(d)!=d.state_digest:frappe.throw('品牌设计内容、来源或实际导出摘要不一致。')
    if value['title']!=d.title or any(source.get(k)!=d.get(k) for k in ('company','project','work')) or d.version_key!=digest([d.work,d.version]):frappe.throw('品牌设计身份与原始依据不一致。')
    if d.status not in ('Saved','Exported') or not isinstance(outputs,list):frappe.throw('品牌设计状态无效。')
    if d.status=='Saved' and (outputs or d.exported_by or d.exported_at):frappe.throw('未导出设计不能登记正式素材。')
    if d.status=='Exported':
        if not d.exported_by or not d.exported_at or [(o.get('page'),o.get('format')) for o in outputs]!=output_slots(value):frappe.throw('导出文件与全部画板不完整对应。')
        names=set()
        for o in outputs:
            if set(o)!=set(('page','format','asset','sha256','byte_size')) or not o['asset'] or o['asset'] in names or not __import__('re').fullmatch('[a-f0-9]{64}',o['sha256']) or type(o['byte_size']) is not int or not 0<o['byte_size']<=25*1024*1024:frappe.throw('品牌导出文件身份或字节登记无效。')
            names.add(o['asset'])
    return value,source,outputs

class BrandDocument(Document):
    def guard(self,*args,**kwargs):
        if self.docstatus or OPERATION.get() not in ('create','export','event','output'):frappe.throw('品牌设计须通过品牌工作台办理。',frappe.PermissionError)
    before_insert=guard
    before_validate=guard

    def validate(self):
        self.guard();old=self.get_doc_before_save();action=OPERATION.get()
        if self.doctype==OUTPUT:
            context=GENERATED.get();a=frappe.get_doc('Rehab Discipline Asset',self.asset)
            if old or action!='output' or not context or context[:2]!=(self.design,frappe.session.user) or self.output_key!=digest([self.design,self.page or '',self.get('format')]) or a.derived_brand_design!=self.design or a.status!='Ready' or (a.company,a.work,a.sha256,a.byte_size)!=(self.company,self.work,self.sha256,self.byte_size):frappe.throw('品牌导出关联只能由实际处理追加保留。')
            return
        if self.doctype==EVENT:
            if old or action!='event' or self.actor!=frappe.session.user or self.action not in ('Created','Exported','Recovered'):frappe.throw('品牌事件只能按实际操作追加。')
            d=frappe.get_doc(DESIGN,self.design)
            if (d.company,d.work,d.content_digest,d.state_digest)!=(self.company,self.work,self.content_digest,self.state_digest):frappe.throw('品牌事件与实际设计不一致。')
            return
        validate_record(self)
        if not old:
            if action!='create' or self.status!='Saved' or self.created_by!=frappe.session.user or not self.version or self.version<1 or not self.request_key or not self.request_digest:frappe.throw('须由实际人员建立已保存、未导出的设计版本。')
            if self.base_design:
                base=frappe.get_doc(DESIGN,self.base_design)
                if (base.company,base.project,base.work)!=(self.company,self.project,self.work) or base.version>=self.version:frappe.throw('复制来源须为同一任务的已有设计版本。')
        else:
            if action!='export' or old.status!='Saved' or self.status!='Exported' or self.exported_by!=frappe.session.user:frappe.throw('旧设计和已导出文件不能覆盖，请另存新版本。')
            same(self,old,{'status','exported_by','exported_at','outputs_json','output_digest','state_digest'})

    def on_trash(self,*args,**kwargs):frappe.throw('品牌版本及导出证据须保留，不能删除、重命名或作废。',frappe.PermissionError)
    before_rename=on_trash
    before_cancel=on_trash
    before_discard=on_trash
