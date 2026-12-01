"""Explicit clinician-reviewed batch activation of individually inspected entries."""
from rehab.function_access import business_whitelist
import re
import frappe
from frappe.utils import now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import validate_note
from rehab.care_catalog import require_access,require_company,can_review
from rehab.care_rules import care_operation
from rehab.knowledge_rules import confirmation
from rehab.protocol_api import checked
from rehab.protocol_permissions import fields_allowed
from rehab.screening_api import atomic
from rehab.acupoint_review_rules import FIELDS,selection,batch_digest

DT='Rehab Acupoint'

def entries(names,lock=False):
    require_access()
    if not can_review('TCM'):frappe.throw('字典核验须由院内临床审核人员执行。',frappe.PermissionError)
    if not frappe.has_permission(DT,'read') or not fields_allowed(DT,set(FIELDS)-{'name','modified'}|{'enabled'}):
        frappe.throw('缺少字典来源或核验字段的读取权限。',frappe.PermissionError)
    names=checked(selection,names);docs=[];rows=[];companies=set()
    for name in names:
        if lock:frappe.db.sql('select name from `tabRehab Acupoint` where name=%s for update nowait',(name,))
        if not _visible_link(DT,name):frappe.throw('不能读取全部所选词条。',frappe.PermissionError)
        doc=frappe.get_doc(DT,name,for_update=lock);doc.check_permission('read');require_company(doc.company)
        if doc.archived_at:frappe.throw('已删除词条不能核验启用。')
        if doc.enabled:frappe.throw('所选词条中已有启用项，请重新选择待核验词条。')
        if not (doc.source_reference or '').strip() or not (doc.source_version or '').strip():frappe.throw('所选词条缺少来源、使用授权依据或版本。')
        parent=None
        if doc.meridian:
            if lock:frappe.db.sql('select name from `tabRehab Acupoint` where name=%s for update nowait',(doc.meridian,))
            if not _visible_link(DT,doc.meridian):frappe.throw('不能读取所选词条的所属经络。',frappe.PermissionError)
            parent=frappe.get_doc(DT,doc.meridian,for_update=lock)
            if parent.company!=doc.company or parent.entry_kind!='Meridian':frappe.throw('所选词条的所属经络不一致。')
        row={k:(str(doc.get(k) or '') if k=='modified' else doc.get(k) or '') for k in FIELDS}
        row['meridian_name']=parent.entry_name if parent else ''
        row['meridian_code']=parent.standard_code if parent else ''
        companies.add(doc.company);docs.append(doc);rows.append(row)
    if len(companies)!=1:frappe.throw('一次只能核验同一机构的词条。')
    return docs,rows

@business_whitelist(methods=['POST'])
def options():
    require_access()
    if not can_review('TCM') or not frappe.has_permission(DT,'read'):frappe.throw('字典核验须由院内临床审核人员执行。',frappe.PermissionError)
    return dict(companies=frappe.get_list('Company',fields=['name'],order_by='name',limit_page_length=501))

@business_whitelist(methods=['POST'])
def pending(company,search='',page_number=1):
    from rehab.patient_portal_rules import page
    require_access()
    if not can_review('TCM') or not frappe.has_permission(DT,'read') or not fields_allowed(DT,{'company','entry_kind','standard_code','entry_name','enabled'}):
        frappe.throw('缺少临床核验或词条来源权限。',frappe.PermissionError)
    require_company(company);p=checked(page,page_number);search=checked(validate_note,search or '','检索词',maximum=100)
    alternatives=None
    if search:
        search=search.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        alternatives=[[DT,key,'like','%'+search+'%'] for key in ('standard_code','entry_name','aliases','pinyin')]
        if not fields_allowed(DT,{'aliases','pinyin'}):frappe.throw('缺少字典检索字段权限。',frappe.PermissionError)
    raw=frappe.get_list(DT,filters={'company':company,'enabled':0,'archived_at':['is','not set']},or_filters=alternatives,fields=['name','entry_kind','standard_code','entry_name'],
        order_by='entry_kind asc,standard_code asc,name asc',limit_start=(p-1)*30,limit_page_length=31)
    rows=[r for r in raw[:30] if _visible_link(DT,r.name)]
    return dict(entries=rows,page=p,has_more=len(raw)>30)

@business_whitelist(methods=['POST'])
def preview(names):
    _,rows=entries(names)
    return dict(rows=rows,count=len(rows),digest=batch_digest(rows))

@business_whitelist(methods=['POST'])
@atomic
def approve(names,expected_digest,review_note,confirmed=False):
    if not checked(confirmation,confirmed,'逐条临床核对'):frappe.throw('须明确确认已经逐条核对所选内容。')
    note=checked(validate_note,review_note,'字典核验说明',required=True,maximum=2000)
    if not isinstance(expected_digest,str) or not re.fullmatch(r'[0-9a-f]{64}',expected_digest):frappe.throw('请先预览并核对所选词条。')
    docs,rows=entries(names,lock=True)
    if batch_digest(rows)!=expected_digest:frappe.throw('所选词条、来源或所属经络已变化，请重新预览。')
    now=now_datetime()
    for doc in docs:
        with care_operation('dictionary_review'):
            doc.enabled=1;doc.reviewed_by=frappe.session.user;doc.reviewed_at=now;doc.review_note=note;doc.save(ignore_permissions=True)
    return dict(count=len(docs),digest=expected_digest,reviewed_at=str(now))
