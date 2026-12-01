"""Permission-checked comparisons of untrusted public extraction snapshots."""
from rehab.function_access import business_whitelist
import json
import frappe
from rehab.protocol_api import checked
from rehab.screening_rules import text
from rehab.quality_discovery_api import check_company,read_candidate
from rehab.quality_discovery_rules import valid_locator
from rehab.quality_auto_api import EVIDENCE,evidence
from rehab.quality_compare_rules import compare as compare_text,section as get_text_section
from rehab.quality_field_evidence import compare_fields

def source(company,kind,name):
    name=checked(text,name,'来源编号')
    if kind=='candidate':
        doc=read_candidate(name)
        if doc.company!=company:frappe.throw('来源候选不属于当前机构。',frappe.PermissionError)
        try:valid=valid_locator(doc.document_id,doc.source_url)
        except (TypeError,ValueError):valid=False
        if not valid:frappe.throw('来源候选的地址或编号不一致。')
        return dict(name=doc.name,url=doc.source_url,sha256=doc.sha256,at=doc.captured_at,kind=kind),json.loads(doc.extraction_json)
    if kind=='evidence':
        doc,value=evidence(name)
        return dict(name=doc.name,url=doc.source_url,sha256=doc.sha256,at=doc.observed_at,kind=kind),value
    frappe.throw('不支持该来源类型。')

def pair(company,kind,left,right):
    check_company(company)
    if kind not in ('candidate','evidence') or not isinstance(left,str) or not isinstance(right,str) or left==right:
        frappe.throw('请选择两份不同的来源。')
    meta_a,a=source(company,kind,left);meta_b,b=source(company,kind,right)
    return meta_a,a,meta_b,b

@business_whitelist(methods=['POST'])
def compare(company,kind,left,right):
    meta_a,a,meta_b,b=pair(company,kind,left,right)
    result=checked(compare_text,a,b)
    return dict(left=meta_a,right=meta_b,comparison=result,
                note='仅比较 PDF 提取的指标区段文字；排版、扫描及识别可能造成差异或遗漏，不证明政策一致、有效或最新版。')

@business_whitelist(methods=['POST'])
def section(company,kind,left,right,code):
    meta_a,a,meta_b,b=pair(company,kind,left,right)
    return dict(left=meta_a,right=meta_b,section=checked(get_text_section,a,b,code),field_clues=checked(compare_fields,a,b,code),
                note='区段为自动提取线索，请对照两个原文件和完整上下文核对。')

@business_whitelist(methods=['POST'])
def evidence_versions(company,name):
    check_company(company);doc,_=evidence(name)
    rows=frappe.get_all(EVIDENCE,filters={'source_url':doc.source_url},fields=['name','sha256','observed_at'],
                        order_by='observed_at desc,name desc',limit_page_length=51)
    return dict(versions=rows[:50],has_more=len(rows)>50,source_url=doc.source_url,
                note='仅列同一转载附件地址的已提取版本，不等于全部官方版本。')
