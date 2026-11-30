"""Preview and atomically create versioned knowledge drafts from supplied JSON."""
import json
import re
import frappe
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.knowledge_rules import ARTICLE,canonical,confirmation,text
from rehab.knowledge_import_rules import batch
from rehab.rehab.doctype.rehab_knowledge_import_batch.rehab_knowledge_import_batch import import_operation
from rehab.screening_api import atomic
from rehab.scheduling_writes import controlled_write
from rehab import knowledge_api as api

DOCTYPE='Rehab Knowledge Import Batch'


def content(company,items,batch_note):
    company=api.checked(text,company,'机构',140);batch_note=api.checked(text,batch_note,'来源及处理说明',1000)
    api.access();api.write_fields(company)
    if not api.can_write() or not _visible_link('Company',company):api.deny()
    values=api.checked(batch,items)
    return company,values,batch_note,digest([company,batch_note,values])


def receipt(doc):
    if doc.actor!=frappe.session.user:api.deny()
    api.access();api.write_fields(doc.company)
    try:
        items=json.loads(doc.items_json)
        if not isinstance(items,list) or canonical(items)!=doc.items_json or digest(items)!=doc.items_digest or len(items)!=doc.item_count:raise ValueError()
    except (ValueError,TypeError):frappe.throw('导入记录摘要不一致。')
    result=[]
    for entry in items:
        article=api.read(ARTICLE,entry['name']);api.sources.content(article)
        if article.company!=doc.company:api.deny()
        result.append(dict(name=article.name,title=article.title,status=article.status,content_changed=article.content_digest!=entry['content_digest']))
    return dict(name=doc.name,company=doc.company,actor=doc.actor,batch_note=doc.batch_note,created_at=str(doc.creation),articles=result,
                note='只建立知识草稿；每篇仍须审核内容、来源和权属后才能发布。')


def preview(company,items,batch_note):
    company,values,batch_note,preview_digest=content(company,items,batch_note)
    return dict(company=company,batch_note=batch_note,count=len(values),digest=preview_digest,
        articles=[dict(title=x['title'],audience=x['audience'],category=x['category'],rights_basis=x['rights_basis'],rights_note=x['rights_note'],references=x['references'],public_access=x['public_access'],review_due_on=x['review_due_on']) for x in values],
        note='本次仅预检；不查询远程链接，不保存、不审核、不发布。请确认每篇来源和使用权。')


def import_batch(company,items,batch_note,expected_digest,request_id,rights_confirmed=False,patient_data_checked=False):
    @atomic
    def run():
        if not api.checked(confirmation,rights_confirmed,'来源和使用权确认') or not api.checked(confirmation,patient_data_checked,'患者资料核对'):
            frappe.throw('须明确确认每篇内容的来源和使用权，并核对不包含可识别患者资料。')
        company,values,note,checksum=content(company,items,batch_note)
        if not isinstance(expected_digest,str) or not re.fullmatch('[0-9a-f]{64}',expected_digest) or expected_digest!=checksum:
            frappe.throw('导入内容或来源说明已变化，请重新预检。')
        key=api.request('knowledge-import-batch',request_id);api.actor_lock()
        existing=frappe.db.sql(f'select name,request_digest from `tab{DOCTYPE}` where request_key=%s for update',(key,),as_dict=True)
        if existing:
            if existing[0].request_digest!=checksum:frappe.throw('同一请求编号不能更换导入内容。')
            return {**receipt(frappe.get_doc(DOCTYPE,existing[0].name)), 'reused':True}
        entries=[]
        for index,value in enumerate(values):
            # Stable item keys bind retries to this actor, batch, index and company.
            item_request='batch_'+digest([request_id,company,index])
            created=api.create_article(company,value,item_request)
            if created.get('reused'):frappe.throw('导入请求与已有独立草稿冲突，整批未保存。')
            row=created['article'];entries.append(dict(name=row['name'],content_digest=row['content_digest']))
        with api.fresh_authority():api.write_fields(company)
        doc=frappe.get_doc(dict(doctype=DOCTYPE,company=company,actor=frappe.session.user,batch_note=note,item_count=len(entries),items_json=canonical(entries),items_digest=digest(entries),request_key=key,request_digest=checksum))
        with import_operation():doc.insert(ignore_permissions=True)
        return {**receipt(doc),'reused':False}
    return run()


def get_batch(name):
    api.access();name=api.checked(text,name,'导入批次',140)
    if not frappe.db.exists(DOCTYPE,name):api.deny()
    return receipt(frappe.get_doc(DOCTYPE,name))


def get_batches(company,page=1):
    api.access();company=api.checked(text,company,'机构',140);api.write_fields(company);page=api.page_number(page)
    rows=frappe.get_all(DOCTYPE,filters={'company':company,'actor':frappe.session.user},fields=['name'],order_by='creation desc,name desc',limit_start=(page-1)*20,limit_page_length=21)
    result=[]
    for row in rows[:20]:
        doc=frappe.get_doc(DOCTYPE,row.name)
        try:
            value=receipt(doc)
            result.append(dict(name=doc.name,created_at=value['created_at'],batch_note=doc.batch_note,count=doc.item_count))
        except frappe.PermissionError:continue
    return dict(batches=result,page=page,has_more=len(rows)>20)
