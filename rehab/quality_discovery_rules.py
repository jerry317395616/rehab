"""Bounded extraction of registered health-department PDFs; codes are unreviewed leads."""
import hashlib
import re
from urllib.parse import quote, unquote_to_bytes, urlsplit
from rehab.quality_catalog import METRICS
from rehab.pdf_extract import extract, pdf_info

CANDIDATE = 'Rehab Quality Candidate'
REVIEW = 'Rehab Quality Candidate Review'
MAX_BYTES = 8 * 1024 * 1024
MAX_PAGES = 60
MAX_TEXT = 180000
TYPES = ('Unclassified', 'Indicator Standard', 'Annual Goal', 'Other')
BASE = 'https://www.nhc.gov.cn'
REPRINT = 'https://wjw.xinjiang.gov.cn'
SHAANXI = 'https://sxwjw.shaanxi.gov.cn'
SX_SECTIONS = {'Notices':'/sy/tzgg/', 'Policy':'/zfxxgk/fdzdgknr/zcwj/wjwwj/', 'Medical':'/ywgz/yzyg/gzdt_887/'}

def document_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-f0-9]{32}', value):
        raise ValueError('请输入国家卫健委附件编号或符合要求的官方 PDF 地址。')
    return value

def source_url(value):
    """Accept only registered HTTPS hosts and bounded documented PDF paths."""
    if isinstance(value,str) and re.fullmatch(r'[a-f0-9]{32}',value):
        return BASE + '/cms-search/downFiles/' + value + '.pdf'
    if not isinstance(value,str) or not value or len(value)>1200 or any(c in value for c in ('\r','\n','\t','\\')):
        raise ValueError('官方附件地址无效。')
    try:parts=urlsplit(value)
    except ValueError as exc:raise ValueError('官方附件地址无效。') from exc
    if parts.scheme!='https' or parts.netloc not in ('www.nhc.gov.cn','wjw.xinjiang.gov.cn','sxwjw.shaanxi.gov.cn') or parts.query or parts.fragment:
        raise ValueError('只接受已登记卫生健康部门的 HTTPS 附件地址，不接受其他主机或参数。')
    if parts.netloc == 'sxwjw.shaanxi.gov.cn':
        prefix=next((p for p in SX_SECTIONS.values() if parts.path.startswith(p)),None)
        if not prefix:raise ValueError('陕西卫健委附件不在登记栏目内。')
        match=re.fullmatch(r'(?:([0-9]{6})/)?([^/]+)',parts.path[len(prefix):])
        if not match:raise ValueError('陕西卫健委附件路径格式无效。')
        name=_filename(match.group(2))
        return SHAANXI+prefix+(match.group(1)+'/' if match.group(1) else '')+quote(name,safe='-._~')
    if parts.netloc == 'wjw.xinjiang.gov.cn':
        match=re.fullmatch(r'/hfpc/ylzl/([0-9]{6})/([a-f0-9]{32})/files/([^/]+)',parts.path)
        if not match:raise ValueError('自治区卫健委转载附件路径格式无效。')
        name=_filename(match.group(3))
        return REPRINT + '/hfpc/ylzl/' + match.group(1) + '/' + match.group(2) + '/files/' + quote(name,safe='-._~')
    legacy=re.fullmatch(r'/cms-search/downFiles/([a-f0-9]{32})\.pdf',parts.path)
    if legacy:return BASE + parts.path
    match=re.fullmatch(r'/([a-z0-9]{1,20})/(c[0-9]{6})/([0-9]{6})/([a-f0-9]{32})/files/([^/]+)',parts.path)
    if not match:raise ValueError('官方附件路径格式无效。')
    name=_filename(match.group(5))
    return BASE + '/' + '/'.join(match.groups()[:4]) + '/files/' + quote(name,safe='-._~')


def _filename(raw):
    try:
        if re.search(r'%(?![0-9A-Fa-f]{2})',raw):raise ValueError('invalid escape')
        name=unquote_to_bytes(raw).decode('utf-8','strict')
    except (ValueError,UnicodeError) as exc:raise ValueError('官方附件文件名编码无效。') from exc
    if (not name.lower().endswith('.pdf') or len(name.encode('utf-8'))>255 or name in ('.','..') or
        any(ord(c)<32 or ord(c)==127 or c in ('/','\\','%','?','#') for c in name)):
        raise ValueError('官方附件文件名无效。')
    return name

def locator_id(url):
    url=source_url(url)
    match=re.fullmatch(re.escape(BASE)+r'/cms-search/downFiles/([a-f0-9]{32})\.pdf',url)
    return match.group(1) if match else 'url-'+hashlib.sha256(url.encode('utf-8')).hexdigest()

def valid_locator(identifier,url):
    return source_url(url)==url and locator_id(url)==identifier

def source_type(value):
    if value is None or value=='':return 'Unclassified'
    if not isinstance(value,str) or value not in TYPES:raise ValueError('来源分类无效。')
    return value

def _extract_pages(data,first,last):
    try:return extract(data,first,last)['pages']
    except ValueError as exc:
        # A dense source can exceed a ten-page extraction budget. Retry only
        # bounded output-size failures, not encrypted or malformed PDFs.
        if first==last or not (str(exc).startswith('本次提取内容过长') or str(exc).startswith('本次提取超过处理限制')):raise
        mid=(first+last)//2
        return _extract_pages(data,first,mid)+_extract_pages(data,mid+1,last)

def parse_pdf(data):
    if not isinstance(data,bytes) or len(data)>MAX_BYTES:raise ValueError('来源文件超过 8 MiB 限制。')
    _,_,total=pdf_info(data,1,1)
    if total>MAX_PAGES:raise ValueError('来源超过 60 页，暂不支持自动提取。')
    pages=[]
    for first in range(1,total+1,10):pages.extend(_extract_pages(data,first,min(first+9,total)))
    if sum(len(p['text']) for p in pages)>MAX_TEXT:raise ValueError('来源文本过长，暂不支持自动提取。')
    locations={}; goals={}
    for p in pages:
        for code in set(re.findall(r'(?<![A-Za-z0-9])REH-[A-Z0-9]{1,12}-[0-9]{2,4}(?![A-Za-z0-9])',p['text'])):
            locations.setdefault(code,[]).append(p['page'])
        for code in set(re.findall(r'(?<![A-Za-z0-9])PIT-[0-9]{4}-[0-9]{2,4}(?![A-Za-z0-9])',p['text'])):
            goals.setdefault(code,[]).append(p['page'])
    baseline={m['code'] for m in METRICS};codes=set(locations)
    return dict(total_pages=total,pages=pages,codes=[dict(code=c,pages=locations[c]) for c in sorted(codes)],
                annual_goals=[dict(code=c,pages=goals[c]) for c in sorted(goals)],
                baseline_only=sorted(baseline-codes),candidate_only=sorted(codes-baseline),
                empty_pages=[p['page'] for p in pages if not p['text'].strip()])
