"""Authorized multi-period hospital accreditation preparation export.

No regulator is contacted and no grading, compliance decision, or policy
applicability is inferred. Every report must independently pass the existing
current-source export gate in the same transaction.
"""
from rehab.function_access import business_whitelist
import base64
import hashlib
import json
import frappe
from frappe.utils import now_datetime
from rehab import quality_api as qa
from rehab.assessment_api import _visible_link
from rehab.knowledge_rules import confirmation
from rehab.protocol_api import actor_lock,checked
from rehab.protocol_permissions import fields_allowed
from rehab.quality_review_pack import build,selected_names
from rehab.quality_rules import REPORT,EVENT
from rehab.screening_api import atomic
from rehab.screening_rules import text

@business_whitelist(methods=['POST'])
@atomic
def export(company,reports,purpose,confirmed=False,criteria=None,inventory_name=None):
    qa.access();company=checked(text,company,'机构',140);purpose=checked(text,purpose,'材料用途',300)
    if not checked(confirmation,confirmed,'材料适用范围及限制'):frappe.throw('请确认材料适用范围及未上报的限制。')
    names=checked(selected_names,reports)
    if not _visible_link('Company',company):frappe.throw('无权读取所选机构。',frappe.PermissionError)
    if not fields_allowed(REPORT,{'definition_digest','mapping_digest'}) or not fields_allowed(EVENT,{'actor','action','reason','event_time','content_digest'}):
        frappe.throw('缺少评审材料所需的报表或审计字段权限。',frappe.PermissionError)
    actor_lock();review=None
    if inventory_name:
        if criteria not in (None,''):frappe.throw('使用审核清单时不能同时提交临时条款。')
        from rehab.quality_inventory_api import read,current_sources
        inventory,value=read(inventory_name,True)
        if inventory.status!='Approved' or inventory.company!=company or [r['name'] for r in value['reports']]!=names:frappe.throw('审核清单、机构或来源报表不一致。')
        current_sources(value,True);criteria=value['criteria']
        review=dict(name=inventory.name,content_digest=inventory.content_digest,created_by=inventory.created_by,reviewed_by=inventory.reviewed_by,reviewed_at=str(inventory.reviewed_at),note='独立审核清单与来源，不代表评审条款达标。')
    records=[];documents=[]
    for name in names:
        doc=qa.read(REPORT,name,True)
        if doc.company!=company:frappe.throw('所选报表必须属于同一可访问机构。',frappe.PermissionError)
        # Reuse every existing status, frozen-dataset, approved-version, mapping,
        # field and source-freshness check; fail the whole package if any fails.
        qa.export_report(name)
        record={key:doc.get(key) for key in ('name','company','department','catalog_version','catalog','source_dataset','operand_mapping','content_digest','definition_digest','mapping_digest','created_by','reviewed_by','status')}
        record.update(period_start=str(doc.period_start),period_end=str(doc.period_end),reviewed_at=str(doc.reviewed_at or ''),
                      content=json.loads(doc.content_json),definition=json.loads(doc.definition_json),metrics=json.loads(doc.result_json))
        records.append(record);documents.append(doc)
    generated_at=str(now_datetime());archive,manifest=checked(build,company,records,frappe.session.user,generated_at,purpose,criteria,review)
    archive_sha=hashlib.sha256(archive).hexdigest()
    for doc in documents:qa.event(doc,'Review Pack Generated','院内评审材料 '+archive_sha[:16]+'；'+purpose[:70])
    if review is not None:
        from rehab.quality_inventory_api import event
        event(inventory,'Exported','院内材料包 '+archive_sha[:16]+'；未上报。')
    return dict(filename='rehab-quality-review-pack.zip',content=base64.b64encode(archive).decode('ascii'),sha256=archive_sha,
                report_count=manifest['report_count'],metric_rows=manifest['metric_rows'],criteria_inventory=manifest.get('criteria_inventory'),limitation=manifest['limitation'])
