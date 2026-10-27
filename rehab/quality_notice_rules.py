"""Untrusted leads from one fixed official provincial reprint section."""
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from rehab.quality_discovery_rules import REPRINT, source_url

MAX_HTML = 1024 * 1024
PREFIX = '/hfpc/ylzl/'
NOTICE = re.compile(r'/hfpc/ylzl/[0-9]{6}/[a-f0-9]{32}\.shtml')

def page_url(page):
    if isinstance(page,bool) or not isinstance(page,int) or not 1 <= page <= 100:
        raise ValueError('页码须为 1 至 100。')
    return REPRINT + PREFIX + ('nav_list.shtml' if page == 1 else f'nav_list_{page}.shtml')

def notice_url(value):
    if not isinstance(value,str) or len(value)>300 or any(c in value for c in ('\r','\n','\t','\\')):
        raise ValueError('通知地址无效。')
    parts=urlsplit(value)
    if parts.scheme!='https' or parts.netloc!='wjw.xinjiang.gov.cn' or parts.query or parts.fragment or not NOTICE.fullmatch(parts.path):
        raise ValueError('只接受登记的自治区卫健委医疗质量栏目通知。')
    return REPRINT+parts.path

class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.current=None;self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a' and self.current is None:
            attrs=dict(attrs);self.current=[attrs.get('href',''),attrs.get('title',''),[]]
    def handle_data(self,data):
        if self.current is not None:self.current[2].append(data)
    def handle_endtag(self,tag):
        if tag=='a' and self.current is not None:
            href,title,text=self.current;self.links.append((href,title or ''.join(text)));self.current=None

def parse_links(body):
    if not isinstance(body,bytes) or len(body)>MAX_HTML:raise ValueError('公开页面过大。')
    try:text=body.decode('utf-8','strict')
    except UnicodeError as exc:raise ValueError('公开页面编码无效。') from exc
    parser=Links();parser.feed(text)
    if len(parser.links)>10000:raise ValueError('公开页面链接过多。')
    return parser.links

def safe_title(value):
    value=' '.join(value.split())
    if not value or len(value)>240 or any(ord(c)<32 or ord(c)==127 for c in value):return ''
    return value

def notices(body,page):
    base=page_url(page);links=parse_links(body);rows=[];seen=set();valid=0
    for href,title in links:
        try:url=notice_url(urljoin(base,href))
        except ValueError:continue
        title=safe_title(title)
        if not title or url in seen:continue
        seen.add(url);valid+=1
        if any(x in title for x in ('质量','质控','康复')) and any(x in title for x in ('指标','目标','质控','康复')):
            rows.append(dict(title=title,url=url))
    if not valid:raise ValueError('未识别栏目通知，网页可能发生变化。')
    if valid>100:raise ValueError('栏目通知超过安全范围。')
    return rows

def attachments(body,notice):
    notice=notice_url(notice);prefix=urlsplit(notice).path.removesuffix('.shtml')+'/files/';seen=set();rows=[]
    if b'SiteName' not in body or '新疆维吾尔自治区卫生健康委员会'.encode() not in body or b'<title>' not in body.lower():
        raise ValueError('未识别自治区卫健委通知页面，页面可能不可用或格式变化。')
    for href,title in parse_links(body):
        try:url=source_url(urljoin(notice,href))
        except ValueError:continue
        parts=urlsplit(url)
        if parts.netloc!='wjw.xinjiang.gov.cn' or not parts.path.startswith(prefix) or url in seen:continue
        title=safe_title(title)
        if not title:continue
        seen.add(url);rows.append(dict(title=title,url=url))
        if len(rows)>50:raise ValueError('通知附件超过安全范围。')
    return rows
