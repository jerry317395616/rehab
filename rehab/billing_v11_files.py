"""Private immutable billing evidence with source-authorized download and replay."""
from rehab.function_access import business_whitelist
import hashlib
import json
import uuid
from posixpath import normpath
from urllib.parse import unquote, urlsplit, urlencode
import frappe
from rehab import billing_v11_store as S
from rehab.billing_v11_models import controlled, _operation, EDITABLE
from rehab.patient_portal_rules import canonical, digest
from rehab.protocol_api import actor_lock, version
from rehab.screening_api import atomic


def capability(doc):
    if doc.kind.startswith(('Insurance','Exception')): return 'insurance_review' if doc.kind.startswith('Exception') else 'insurance'
    if doc.kind.startswith(('Catalog','Mapping','Price')): return 'catalog'
    if doc.kind=='Difference':return 'billing'
    if doc.kind=='DifferenceReview':return 'billing' if doc.author==frappe.session.user else 'reconcile'
    if doc.kind in ('Reconciliation','ReconciliationReport'): return 'reconcile'
    return 'billing'


def parent(record,expected=None,write=False):
    if frappe.db.exists('Rehab Insurance Check',record):
        from rehab.billing_v11_insurance import read_check
        d,_,_=read_check(record)
        S.policy.require('insurance_review' if write else 'read',d.company)
        if write and str(d.checked_at)!=str(expected): frappe.throw('原医保校验已变化，请刷新。')
        return d
    d=S.read(record,lock=write)
    if write:
        S.policy.require(capability(d),d.company,d.department or '')
        if d.kind.startswith('Insurance'):
            S.policy.require_global_scope(capability(d),d.company)
            if d.kind in ('InsuranceCode','InsuranceRule') and d.author!=frappe.session.user:S.deny('只能为本人可维护的医保草稿上传办理证据。')
        if d.kind=='DifferenceReview' and frappe.session.user not in (d.author,d.reviewer):S.deny('只有本次处理申请人或指定复核人可补充办理证据。')
        if d.status not in EDITABLE and not (d.kind=='InsuranceTrial' and d.status=='Completed') or d.kind in ('Output','Evidence','InsuranceEvidence'):
            frappe.throw('此版本不能追加办理证据，请在新的草稿或处置申请中上传。')
        version(d,expected)
    return d


def pdf(data,filename):
    from rehab.billing_v11_file_rules import validate_pdf
    return S.rule(validate_pdf,data,filename)


def location(file):
    return '/api/method/rehab.billing_v11_files.download?'+urlencode({'name':file})


def authorized_file(name,skip_record=None):
    file=frappe.get_doc('File',name)
    if file.attached_to_doctype!=S.RECORD or not file.attached_to_name or not file.is_private:
        S.deny('此附件不属于费用与医保受控证据。')
    skip={skip_record} if isinstance(skip_record,str) else set(skip_record or ())
    evidence=frappe.get_doc(S.RECORD,file.attached_to_name)
    if evidence.kind not in ('Evidence','InsuranceEvidence'):S.deny('附件缺少独立证据记录。')
    value=S.value(evidence)
    if digest(value)!=evidence.content_digest or value.get('file')!=file.name:S.deny('附件身份或证据摘要不一致。')
    original=value['record']
    if original in skip:
        original_doc=frappe.get_doc(S.RECORD,original)
        S.policy.require('read',original_doc.company,original_doc.department or '')
    else:parent(original)
    if evidence.company!=frappe.db.get_value(S.RECORD,original,'company') and not frappe.db.exists('Rehab Insurance Check',original):S.deny('附件与机构范围不一致。')
    content=file.get_content()
    if isinstance(content,str):content=content.encode()
    if hashlib.sha256(content).hexdigest()!=value['sha256']:frappe.throw('文件完整性校验失败。')
    return file


@business_whitelist(methods=['POST'])
@atomic
def upload(record,expected_modified,request):
    try:uuid.UUID(str(request))
    except (ValueError,TypeError):frappe.throw('附件请求编号无效。')
    actor_lock()
    uploaded=frappe.request.files.get('file')
    if not uploaded:frappe.throw('请选择PDF证据。')
    data=uploaded.read(16*1024*1024+1)
    filename=str(uploaded.filename or '').replace('\\','/').split('/')[-1][:160]
    sha=pdf(data,filename); signature=digest([record,expected_modified,filename,sha])
    old=frappe.db.get_value(S.OP,{'actor':frappe.session.user,'request_id':request},['name','request_digest'],as_dict=True)
    if old:
        if old.request_digest!=signature:frappe.throw('同一上传请求不能更换文件或原对象。')
        return receipt(request)
    original=parent(record,expected_modified,True)
    # Independent evidence record avoids changing frozen clinical/financial bodies.
    is_check=original.doctype=='Rehab Insurance Check'
    body=dict(record=record,file=None,sha256=sha,file_name=filename,size=len(data))
    if is_check:body['check']=record
    evidence=S.create('InsuranceEvidence' if is_check else 'Evidence','私有PDF证据',body,company=original.company,status='Draft',
        source_doctype='' if is_check else S.RECORD,source_name='' if is_check else record)
    with controlled():
        file=frappe.get_doc(dict(doctype='File',file_name=filename,is_private=1,attached_to_doctype=S.RECORD,attached_to_name=evidence.name,content=data)).insert(ignore_permissions=True)
    body=S.value(evidence);body['file']=file.name
    S.update(evidence,body,'Completed','Evidence Uploaded','上传原对象的私有PDF证据。')
    if original.doctype==S.RECORD:S.log(original,'Evidence Uploaded',evidence.name)
    result=dict(name=file.name,file=file.name,file_name=file.file_name,url=location(file.name),record=record,evidence=evidence.name,request_id=request,found=True)
    with controlled():
        frappe.get_doc(dict(doctype=S.OP,actor=frappe.session.user,request_id=request,action='evidence.upload',request_digest=signature,target=evidence.name,refs_json=canonical([dict(kind='source',doctype='File',name=file.name)]),receipt_json=canonical(result),extra_json='{}')).insert(ignore_permissions=True)
    return result


@business_whitelist(methods=['POST'])
def receipt(request):
    S.access()
    name=frappe.db.get_value(S.OP,{'actor':frappe.session.user,'request_id':request,'action':'evidence.upload'},'name')
    if not name:return dict(found=False,request_id=request)
    op=frappe.get_doc(S.OP,name);value=json.loads(op.receipt_json)
    authorized_file(value['file'])
    return value


@business_whitelist(methods=['GET'])
def download(name):
    file=authorized_file(name);data=file.get_content()
    evidence=frappe.get_doc(S.RECORD,file.attached_to_name)
    S.log(evidence,'Evidence Downloaded','已按当前原业务权限核验下载。')
    frappe.local.response.filename=file.file_name
    frappe.local.response.filecontent=data
    frappe.local.response.type='download'
    frappe.local.response.display_content_as='attachment'
    frappe.db.commit()


class BillingFileMixin:
    def before_insert(self):
        if self.attached_to_doctype==S.RECORD and not _operation.get():S.deny('费用附件只能通过受控上传入口登记。')
        if self.file_url and not _operation.get():
            path=normpath(unquote(urlsplit(self.file_url).path))
            if path.startswith('/private/files/') and frappe.db.exists('File',{'file_url':path,'attached_to_doctype':S.RECORD}):S.deny('禁止复制费用证据物理入口。')
        return super().before_insert()
    def validate(self):
        old=self.get_doc_before_save()
        if self.attached_to_doctype==S.RECORD or old and old.attached_to_doctype==S.RECORD:
            if not self.is_new() or not _operation.get() or not self.is_private:S.deny('费用证据不可修改、公开或改挂对象。')
        return super().validate()
    def on_trash(self):
        if self.attached_to_doctype==S.RECORD:S.deny('费用证据及审计历史须持续保留。')
        return super().on_trash()


def permission(doc,*args,**kwargs):
    if doc.attached_to_doctype==S.RECORD:return False
    from rehab.document_v10_files import permission as previous
    return previous(doc,*args,**kwargs)


def query(user=None):
    from rehab.document_v10_files import query as previous
    old=previous(user);ours="coalesce(`tabFile`.attached_to_doctype,'')!='Rehab Billing Workspace'"
    return ours+' and ('+old+')' if old else ours


def guard():
    request=getattr(frappe.local,'request',None)
    if request is None:return
    path=normpath(unquote(request.path))
    if path.startswith('/private/files/') and frappe.db.exists('File',{'file_url':path,'attached_to_doctype':S.RECORD}):
        S.deny('费用证据须从原业务的受控下载入口核验授权。')
