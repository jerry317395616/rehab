"""Bounded discovery from public NHC listing pages; all results are leads only."""
import re
from urllib.parse import urljoin,urlsplit
from rehab.quality_discovery_rules import BASE,source_url
from rehab.quality_notice_rules import parse_links,safe_title
from rehab.quality_catalog import NHC_PDF_URL,SOURCE_PAGE

SCHEMA='rehab-quality-national-watch-v1'
PAGES=(('Regulations',1),('Regulations',2),('Regulations',3),('Medical Policy',1))
MAX_NOTICES=300
TERMS=('康复','医疗质量','质量控制','质控','质量安全','医院评审')
# A fixed, verified reference, not a claim that the latest national standard
# has been discovered. New observations freeze this allowlist independently.
REGISTERED_REFERENCES=({'url':NHC_PDF_URL,'title':'2022康复质控指标国家原件（登记参考）','notice':SOURCE_PAGE},)

def listing_url(section,page):
    if (section,page) not in PAGES or isinstance(page,bool):raise ValueError('国家公开栏目范围无效。')
    if section=='Medical Policy':return BASE+'/yzygj/c100068/new_list.shtml'
    return BASE+'/wjw/gfxwjj/'+('list.shtml' if page==1 else f'list_{page}.shtml')

def notice_url(value):
    if not isinstance(value,str) or len(value)>400 or any(c in value for c in ('\r','\n','\t','\\','%')):raise ValueError('国家通知地址无效。')
    try:parts=urlsplit(value)
    except ValueError as exc:raise ValueError('国家通知地址无效。') from exc
    if parts.scheme!='https' or parts.netloc!='www.nhc.gov.cn' or parts.query or parts.fragment:raise ValueError('只接受国家卫健委公开通知。')
    if not re.fullmatch(r'/[a-z0-9]{1,20}/(?:c[a-z0-9]{1,20}|gfxwj)/20[0-9]{4}/[a-f0-9]{32}\.shtml',parts.path):raise ValueError('国家通知路径不在受控范围。')
    return BASE+parts.path

def links(body):
    if not isinstance(body,bytes) or b'<title' not in body.lower() or '国家卫生健康'.encode('utf-8') not in body:raise ValueError('未识别国家卫健委页面。')
    return parse_links(body)

def notices(body,section,page):
    base=listing_url(section,page);rows=[];seen=set();valid=0
    for href,title in links(body):
        try:url=notice_url(urljoin(base,href))
        except ValueError:continue
        title=safe_title(title)
        if not title or url in seen:continue
        seen.add(url);valid+=1
        if any(term in title for term in TERMS):rows.append(dict(title=title,url=url))
    if not valid:raise ValueError('未识别栏目通知，页面可能无法访问或结构已变化。')
    if valid>100:raise ValueError('栏目通知超过安全范围。')
    return rows

def attachments(body,notice):
    notice=notice_url(notice);prefix=urlsplit(notice).path.removesuffix('.shtml')+'/files/';seen=set();rows=[]
    for href,title in links(body):
        try:url=source_url(urljoin(notice,href))
        except ValueError:continue
        parts=urlsplit(url)
        legacy=re.fullmatch(r'/cms-search/downFiles/[a-f0-9]{32}\.pdf',parts.path)
        if parts.netloc!='www.nhc.gov.cn' or not (parts.path.startswith(prefix) or legacy) or url in seen:continue
        title=safe_title(title)
        if not title:continue
        seen.add(url);rows.append(dict(title=title,url=url))
        if len(rows)>50:raise ValueError('通知附件超过安全范围。')
    return rows

def consolidate(pages):
    found={}
    for section,page,rows in pages:
        listing_url(section,page)
        if not isinstance(rows,list) or len(rows)>100:raise ValueError('公开栏目结果无效。')
        for row in rows:
            if not isinstance(row,dict) or set(row)!={'title','url'}:raise ValueError('公开通知格式无效。')
            url=notice_url(row['url']);title=safe_title(row['title'])
            if not title:raise ValueError('公开通知标题无效。')
            if url in found and found[url]['title']!=title:raise ValueError('同一通知标题不一致。')
            if url not in found:found[url]=dict(url=url,title=title,origins=[])
            origin=dict(section=section,page=page)
            if origin not in found[url]['origins']:found[url]['origins'].append(origin)
    if len(found)>MAX_NOTICES:raise ValueError('公开通知超出观察范围。')
    return sorted(found.values(),key=lambda x:x['url'])

def compare(old,current):
    if old is None:return None
    before={r['url']:r for r in old};after={r['url']:r for r in current}
    return dict(added=[after[k] for k in sorted(after.keys()-before.keys())],retitled=[{**after[k],'previous_title':before[k]['title']} for k in sorted(after.keys()&before.keys()) if before[k]['title']!=after[k]['title']],outside=[before[k] for k in sorted(before.keys()-after.keys())])
