"""Conservative extraction: source text and code locations, not approved formulae."""
import re
from rehab.quality_catalog import METRICS
from rehab.pdf_extract import extract, pdf_info

CANDIDATE = 'Rehab Quality Candidate'
REVIEW = 'Rehab Quality Candidate Review'
MAX_BYTES = 8 * 1024 * 1024
MAX_PAGES = 30
MAX_TEXT = 90000

def document_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-f0-9]{32}', value):
        raise ValueError('请输入国家卫健委附件链接中的 32 位小写文件编号。')
    return value

def source_url(value):
    return 'https://www.nhc.gov.cn/cms-search/downFiles/' + document_id(value) + '.pdf'

def parse_pdf(data):
    if not isinstance(data, bytes) or len(data) > MAX_BYTES:
        raise ValueError('来源文件超过 8 MiB 限制。')
    _, _, total = pdf_info(data, 1, 1)
    if total > MAX_PAGES:
        raise ValueError('来源超过 30 页，暂不支持自动提取。')
    pages = []
    for first in range(1, total + 1, 10):
        pages.extend(extract(data, first, min(first + 9, total))['pages'])
    if sum(len(p['text']) for p in pages) > MAX_TEXT:
        raise ValueError('来源文本过长，暂不支持自动提取。')
    locations = {}
    for p in pages:
        for code in set(re.findall(r'(?<![A-Za-z0-9])REH-[A-Z0-9]{1,12}-[0-9]{2,4}(?![A-Za-z0-9])', p['text'])):
            locations.setdefault(code, []).append(p['page'])
    baseline = {m['code'] for m in METRICS}
    codes = set(locations)
    return dict(total_pages=total, pages=pages, codes=[dict(code=c, pages=locations[c]) for c in sorted(codes)],
                baseline_only=sorted(baseline-codes), candidate_only=sorted(codes-baseline),
                empty_pages=[p['page'] for p in pages if not p['text'].strip()])
