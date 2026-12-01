"""Permission-scoped, read-only drafting aids; no catalog is created or approved."""
from rehab.function_access import business_whitelist
import json
import frappe
from rehab.protocol_api import checked
from rehab.screening_rules import text
from rehab.quality_discovery_api import check_company,read_candidate
from rehab.quality_discovery_rules import valid_locator
from rehab.quality_version_api import read as read_catalog,source_relevant,current_state
from rehab.quality_catalog import VERSION
from rehab.quality_rules import frozen_definition
from rehab.quality_form_rules import hints,exact_reference

def approved_source(company,name):
    check_company(company,True);source=read_candidate(checked(text,name,'来源候选编号'))
    if source.company!=company:frappe.throw('来源候选不属于当前机构。',frappe.PermissionError)
    if source.source_type and source.source_type!='Indicator Standard':frappe.throw('只有指标标准候选可以编制指标表单。')
    try:valid=valid_locator(source.document_id,source.source_url)
    except (ValueError,TypeError):valid=False
    if not valid:frappe.throw('来源候选地址或编号不一致。')
    source_relevant(source)
    return source,json.loads(source.extraction_json)

@business_whitelist(methods=['POST'])
def suggest(company,candidate):
    source,parsed=approved_source(company,candidate);result=checked(hints,parsed)
    return dict(source=source.name,source_sha256=source.sha256,**result)

@business_whitelist(methods=['POST'])
def reference(company,candidate,reference):
    source,parsed=approved_source(company,candidate)
    if reference=='builtin-2022':
        base=frozen_definition();label=VERSION
    else:
        doc=read_catalog(checked(text,reference,'参考指标版本'))
        if doc.company!=company or doc.status!='Approved' or current_state(doc.name)!='Approved':
            frappe.throw('参考版本必须是本机构当前有效的已审核版本。',frappe.PermissionError)
        base=json.loads(doc.definition_json);label=doc.version
    info=dict(name=source.name,sha256=source.sha256,source_url=source.source_url,total_pages=parsed['total_pages'])
    value=checked(exact_reference,info,base)
    return dict(source=source.name,source_sha256=source.sha256,reference=label,**value)
