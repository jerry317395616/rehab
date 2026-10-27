"""Bounded untrusted leads from fixed Shaanxi provincial health sections."""
import re
from datetime import date
from urllib.parse import urljoin,urlsplit
from rehab.quality_discovery_rules import SHAANXI,SX_SECTIONS,source_url
from rehab.quality_notice_rules import parse_links,safe_title

PAGES=(1,2)
SCHEMA='rehab-quality-shaanxi-watch-v1'
MAX_NOTICES=300
MAX_LISTING_PAGE=100
MAX_SEARCH_PAGES=5
KEYWORDS=('康复','质控','医疗质量','质量控制','质量安全','医疗安全','改进目标','质控指标')

def listing_url(section,page):
    if not isinstance(section,str) or section not in SX_SECTIONS or isinstance(page,bool) or not isinstance(page,int) or not 1<=page<=MAX_LISTING_PAGE:
        raise ValueError('陕西公开栏目范围无效。')
    return SHAANXI+SX_SECTIONS[section]+('index.html' if page==1 else f'index_{page-1}.html')


def page_url(section,page):
    if page not in PAGES or isinstance(page,bool):raise ValueError('自动观察页码无效。')
    return listing_url(section,page)


def search_pages(section,start,end):
    def number(value):
        if isinstance(value,bool) or not isinstance(value,(str,int)) or not re.fullmatch(r'[1-9][0-9]{0,2}',str(value)):
            raise ValueError('历史栏目页码须为 1 至 100 的整数。')
        return int(value)
    first,last=number(start),number(end)
    listing_url(section,first);listing_url(section,last)
    if first>last or last-first+1>MAX_SEARCH_PAGES:raise ValueError('请按顺序选择不超过 5 页。')
    return [(section,n) for n in range(first,last+1)]


def notice_url(value):
    if not isinstance(value,str) or len(value)>300 or any(c in value for c in ('\r','\n','\t','\\')):raise ValueError('陕西通知地址无效。')
    try:parts=urlsplit(value)
    except ValueError as exc:raise ValueError('陕西通知地址无效。') from exc
    if parts.scheme!='https' or parts.netloc!='sxwjw.shaanxi.gov.cn' or parts.query or parts.fragment:raise ValueError('只接受陕西卫健委登记栏目通知。')
    section=next((k for k,p in SX_SECTIONS.items() if parts.path.startswith(p)),None)
    if not section:raise ValueError('通知不在陕西登记栏目内。')
    prefix=SX_SECTIONS[section];m=re.fullmatch(r'(20[0-9]{4})/t(20[0-9]{6})_([0-9]{1,12})\.html',parts.path[len(prefix):])
    if not m or m.group(1)!=m.group(2)[:6]:raise ValueError('陕西通知路径格式无效。')
    try:date(int(m.group(2)[:4]),int(m.group(2)[4:6]),int(m.group(2)[6:8]))
    except ValueError as exc:raise ValueError('陕西通知日期无效。') from exc
    return SHAANXI+parts.path

def section_of(notice):
    path=urlsplit(notice_url(notice)).path
    return next(k for k,p in SX_SECTIONS.items() if path.startswith(p))

def valid_page(body):
    if not isinstance(body,bytes) or b'<title' not in body.lower() or '陕西省卫生健康委员会'.encode('utf8') not in body:
        raise ValueError('未识别陕西卫健委页面。')
    return parse_links(body)

def notices(body,section,page):
    base=listing_url(section,page);rows=[];seen=set();valid=0
    for href,title in valid_page(body):
        try:url=notice_url(urljoin(base,href))
        except ValueError:continue
        if section_of(url)!=section or url in seen:continue
        title=safe_title(title)
        if not title:continue
        seen.add(url);valid+=1
        if any(term in title for term in KEYWORDS):rows.append(dict(title=title,url=url))
    if not valid:raise ValueError('未识别当前栏目通知，页面可能发生变化。')
    if valid>100:raise ValueError('栏目通知超过安全范围。')
    return rows

def attachments(body,notice):
    notice=notice_url(notice);section=section_of(notice);directory=urlsplit(notice).path.rsplit('/',1)[0]+'/'
    seen=set();rows=[]
    for href,title in valid_page(body):
        try:url=source_url(urljoin(notice,href))
        except ValueError:continue
        parts=urlsplit(url);path=parts.path
        if parts.netloc!='sxwjw.shaanxi.gov.cn' or not (path.startswith(directory) or path.rsplit('/',1)[0]+'/'==SX_SECTIONS[section]) or url in seen:continue
        title=safe_title(title)
        if not title:continue
        seen.add(url);rows.append(dict(title=title,url=url))
        if len(rows)>50:raise ValueError('通知附件超过安全范围。')
    return rows

def consolidate(pages):
    found={}
    for section,page,rows in pages:
        page_url(section,page)
        if not isinstance(rows,list) or len(rows)>100:raise ValueError('公开栏目结果无效。')
        for row in rows:
            if not isinstance(row,dict) or set(row)!={'title','url'}:raise ValueError('公开通知格式无效。')
            url=notice_url(row['url']);title=safe_title(row['title'])
            if section_of(url)!=section or not title:raise ValueError('通知来源不一致。')
            if url in found and found[url]['title']!=title:raise ValueError('同一通知标题不一致。')
            if url not in found:found[url]=dict(url=url,title=title,section=section,page=page)
    if len(found)>MAX_NOTICES:raise ValueError('公开通知超出观察范围。')
    return sorted(found.values(),key=lambda x:(x['section'],x['page'],x['url']))

def compare(old,current):
    if old is None:return None
    before={r['url']:r for r in old};after={r['url']:r for r in current}
    return dict(added=[after[k] for k in sorted(after.keys()-before.keys())],
        retitled=[{**after[k],'previous_title':before[k]['title']} for k in sorted(before.keys()&after.keys()) if before[k]['title']!=after[k]['title']],
        outside=[before[k] for k in sorted(before.keys()-after.keys())])
