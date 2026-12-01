"""Capture public NHC PDF text for independent human review; no catalogue activation."""
from rehab.function_access import business_whitelist
import hashlib
import json
import urllib.error
import urllib.request
import frappe
from frappe.utils import now_datetime
from rehab.assessment_api import _visible_link
from rehab.assessment_rules import digest
from rehab.knowledge_api import fresh_authority
from rehab.knowledge_permissions import reviewer
from rehab.knowledge_rules import confirmation
from rehab.protocol_api import actor_lock, checked, request_key
from rehab.protocol_permissions import fields_allowed
from rehab.quality_api import FixedRedirect
from rehab.quality_discovery_permissions import permission
from rehab.quality_discovery_rules import CANDIDATE, REVIEW, MAX_BYTES, source_url, locator_id, source_type, parse_pdf
from rehab.quality_notice_rules import MAX_HTML, page_url, notice_url, notices, attachments
from rehab.quality_manual_source_rules import pdf_bytes,source_note
from rehab.quality_permissions import reader, writer
from rehab.screening_api import atomic
from rehab.screening_rules import canonical, screening_operation, text

CANDIDATE_FIELDS = {'company','document_id','source_url','sha256','created_by','captured_at','extraction_json','extraction_digest','request_key','request_digest','source_type','capture_method','source_note'}
REVIEW_FIELDS = {'candidate','actor','reviewed_at','verdict','note','manual_verified'}

def require(doctype, fields):
    if not fields_allowed(doctype, fields): frappe.throw('质控来源字段权限不足。', frappe.PermissionError)

def check_company(company, write=False):
    if not reader() or (write and not writer()) or not _visible_link('Company', company):
        frappe.throw('无权访问此机构的质控来源。', frappe.PermissionError)

def read_candidate(name, lock=False):
    if not reader(): frappe.throw('无权查看质控来源。', frappe.PermissionError)
    require(CANDIDATE, CANDIDATE_FIELDS - {'request_key','request_digest'})
    doc = frappe.get_doc(CANDIDATE, checked(text, name, '编号'), for_update=lock)
    doc.check_permission('read')
    if not permission(doc, 'read'): frappe.throw('无权查看此机构的质控来源。', frappe.PermissionError)
    if digest(json.loads(doc.extraction_json)) != doc.extraction_digest: frappe.throw('来源提取摘要不一致。')
    return doc

def fetch(locator):
    # Fixed health-department hosts and strict path formats; no redirects or proxies.
    request = urllib.request.Request(source_url(locator), headers={'User-Agent':'RehabQualitySource/1.0'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), FixedRedirect()).open(request, timeout=15) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or not data.startswith(b'%PDF-'): raise ValueError('来源不是有效 PDF 或超过 8 MiB。')
    return data


def fetch_notice(url):
    request = urllib.request.Request(url, headers={'User-Agent':'RehabQualitySource/1.0'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), FixedRedirect()).open(request, timeout=15) as response:
        data = response.read(MAX_HTML + 1)
    if len(data)>MAX_HTML:raise ValueError('公开页面过大。')
    return data


@business_whitelist(methods=['POST'])
def discover_notices(company, page=1):
    check_company(company, True)
    try:
        if isinstance(page, bool) or not str(page).isdigit():raise ValueError('页码无效。')
        page=int(page); url=page_url(page); rows=notices(fetch_notice(url),page)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        frappe.throw('自治区卫健委栏目暂不可用或页面格式变化；未完成本页检索。')
    with fresh_authority():check_company(company, True)
    return dict(page=page,source_url=url,notices=rows,scope='仅检索自治区卫健委医疗质量栏目本页，不代表全国最新或完整结果。')


@business_whitelist(methods=['POST'])
def notice_attachments(company, notice):
    check_company(company, True)
    try:
        url=notice_url(notice);rows=attachments(fetch_notice(url),url)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        frappe.throw('自治区卫健委通知暂不可用或地址无效；未完成附件检索。')
    with fresh_authority():check_company(company, True)
    return dict(notice_url=url,attachments=rows,scope='自治区卫健委转载；请核对正文、附件及国家原始通知。')

def save(doc):
    with screening_operation('quality_discovery'): doc.insert(ignore_permissions=True)
    return doc

@business_whitelist(methods=['POST'])
@atomic
def capture(company, source_id, request_id, document_type=None):
    check_company(company, True); require(CANDIDATE, CANDIDATE_FIELDS - {'request_key','request_digest'})
    url = checked(source_url, source_id); source_id = checked(locator_id, url); kind = checked(source_type, document_type)
    key = request_key('quality-source-candidate', request_id); payload = digest([company, source_id] if kind=='Unclassified' else [company, source_id, kind])
    try: data = fetch(url)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        frappe.throw('无法读取该卫生健康部门 PDF；请检查登记地址或稍后重试。未生成候选。')
    parsed = checked(parse_pdf, data)
    # Recheck permissions on a fresh connection after potentially long external fetch/extraction.
    with fresh_authority():
        check_company(company, True); require(CANDIDATE, CANDIDATE_FIELDS - {'request_key','request_digest'})
    actor_lock()
    prior = frappe.db.get_value(CANDIDATE, {'request_key':key}, ['name','request_digest'], as_dict=True)
    if prior:
        if prior.request_digest != payload: frappe.throw('此请求编号已用于其他来源。')
        return get_candidate(prior.name)
    doc = save(frappe.get_doc(dict(doctype=CANDIDATE, company=company, document_id=source_id, source_url=url, source_type=kind,capture_method='Fetched',
        sha256=hashlib.sha256(data).hexdigest(), created_by=frappe.session.user, captured_at=now_datetime(),
        extraction_json=canonical(parsed), extraction_digest=digest(parsed), request_key=key, request_digest=payload)))
    return get_candidate(doc.name)

@business_whitelist(methods=['POST'])
@atomic
def capture_copy(company,source_id,document_type,copy_base64,provenance,confirmed,public_confirmed,request_id):
    """Extract a user-provided copy without treating it as server-verified origin."""
    check_company(company,True);require(CANDIDATE,CANDIDATE_FIELDS-{'request_key','request_digest'})
    url=checked(source_url,source_id);identifier=checked(locator_id,url);kind=checked(source_type,document_type)
    note=checked(source_note,provenance)
    if not checked(confirmation,confirmed,'副本来源及未验证提示'):frappe.throw('请确认副本来源，并了解服务器尚未核验其真实性。')
    if not checked(confirmation,public_confirmed,'公开资料及无患者信息'):frappe.throw('仅可录入不含患者个人信息的公开资料。')
    data=checked(pdf_bytes,copy_base64);sha=hashlib.sha256(data).hexdigest();parsed=checked(parse_pdf,data)
    with fresh_authority():
        check_company(company,True);require(CANDIDATE,CANDIDATE_FIELDS-{'request_key','request_digest'})
    actor_lock();key=request_key('quality-source-copy',request_id);payload=digest([company,identifier,kind,sha,note])
    prior=frappe.db.get_value(CANDIDATE,{'request_key':key},['name','request_digest'],as_dict=True)
    if prior:
        if prior.request_digest!=payload:frappe.throw('此请求编号已用于其他副本。')
        return get_candidate(prior.name)
    doc=save(frappe.get_doc(dict(doctype=CANDIDATE,company=company,document_id=identifier,source_url=url,source_type=kind,
        capture_method='Provided Copy',source_note=note,sha256=sha,created_by=frappe.session.user,captured_at=now_datetime(),
        extraction_json=canonical(parsed),extraction_digest=digest(parsed),request_key=key,request_digest=payload)))
    return get_candidate(doc.name)

@business_whitelist()
def list_candidates(company):
    check_company(company); require(CANDIDATE, CANDIDATE_FIELDS - {'request_key','request_digest','extraction_json'})
    return frappe.get_list(CANDIDATE, filters={'company':company}, fields=['name','document_id','source_type','capture_method','sha256','created_by','captured_at'], order_by='creation desc', limit_page_length=50)

@business_whitelist()
def get_candidate(name):
    doc = read_candidate(name); require(REVIEW, REVIEW_FIELDS)
    reviews = frappe.get_list(REVIEW, filters={'candidate':doc.name}, fields=['actor','reviewed_at','verdict','note','manual_verified'], order_by='creation desc', limit_page_length=100)
    return dict(name=doc.name, company=doc.company, document_id=doc.document_id, source_url=doc.source_url, source_type=doc.source_type or 'Unclassified', sha256=doc.sha256,
                capture_method=doc.capture_method or 'Fetched',source_note=doc.source_note or '',created_by=doc.created_by, captured_at=doc.captured_at, extraction=json.loads(doc.extraction_json),
                extraction_digest=doc.extraction_digest, reviews=reviews,
                can_review=bool(writer() and reviewer() and frappe.session.user != doc.created_by),
                can_create_catalog=not doc.source_type or doc.source_type=='Indicator Standard')

@business_whitelist(methods=['POST'])
@atomic
def review_candidate(name, verdict, note,manual_copy_confirmed=False):
    actor_lock(); doc = read_candidate(name, True); require(REVIEW, REVIEW_FIELDS)
    if not writer() or not reviewer() or frappe.session.user == doc.created_by:
        frappe.throw('须由有权查看此机构的独立临床审核人复核。', frappe.PermissionError)
    if verdict not in ('Relevant','Not Relevant','Unclear'): frappe.throw('复核结论无效。')
    note = checked(text, note, '复核说明', 2000)
    verified=False
    if (doc.capture_method or 'Fetched')=='Provided Copy' and verdict=='Relevant':
        verified=checked(confirmation,manual_copy_confirmed,'人工核对来源及副本')
        if not verified:frappe.throw('请确认已独立核对副本与其声明来源。')
    save(frappe.get_doc(dict(doctype=REVIEW, candidate=doc.name, actor=frappe.session.user, reviewed_at=now_datetime(), verdict=verdict, note=note,manual_verified=verified)))
    return get_candidate(name)
