"""Bounded task list for unreviewed public PDF extraction."""
from rehab.quality_notice_rules import notice_url as xinjiang_notice_url, safe_title
from rehab.quality_sx_notice_rules import notice_url as shaanxi_notice_url,section_of
from rehab.quality_national_notice_rules import notice_url as national_notice_url,REGISTERED_REFERENCES
from rehab.quality_discovery_rules import SX_SECTIONS
from rehab.quality_discovery_rules import source_url
from urllib.parse import urlsplit
SCHEMA='rehab-quality-auto-v1'
MAX_NOTICES=300
MAX_PDFS=200
MAX_ATTEMPTS=3


def notice_url(value):
    try:return xinjiang_notice_url(value)
    except ValueError:
        try:return shaanxi_notice_url(value)
        except ValueError:return national_notice_url(value)

def initial(notices,source_incomplete=False,registered_references=None):
    if not isinstance(notices,list) or len(notices)>MAX_NOTICES:raise ValueError('观察通知范围过大。')
    tasks=[];seen=set()
    refs=[] if registered_references is None else registered_references
    if not isinstance(refs,list) or len(refs)>len(REGISTERED_REFERENCES):raise ValueError('登记参考附件范围无效。')
    for row in refs:
        if not isinstance(row,dict) or row not in REGISTERED_REFERENCES or row['url'] in seen:raise ValueError('登记参考附件无效或重复。')
        url=source_url(row['url']);parent=national_notice_url(row['notice']);title=safe_title(row['title'])
        seen.add(url);tasks.append(dict(kind='PDF',url=url,title=title,status='Pending',attempts=0,error='',evidence='',notice=parent,origin='Registered Reference'))
    for row in notices:
        url=notice_url(row['url']);title=safe_title(row['title'])
        if not title or url in seen:raise ValueError('观察通知不完整或重复。')
        seen.add(url);tasks.append(dict(kind='Notice',url=url,title=title,status='Pending',attempts=0,error='',evidence=''))
    result=dict(schema=SCHEMA,tasks=tasks,omitted=0)
    if source_incomplete:result['source_incomplete']=True
    return result

def add_attachments(state,notice,rows):
    if not isinstance(rows,list) or len(rows)>50:raise ValueError('附件列表超过范围。')
    count=sum(t['kind']=='PDF' for t in state['tasks']);known={t['url'] for t in state['tasks'] if t['kind']=='PDF'}
    for row in rows:
        url=source_url(row['url']);title=safe_title(row['title'])
        parent=notice_url(notice);notice_parts=urlsplit(parent);parts=urlsplit(url)
        if notice_parts.netloc=='wjw.xinjiang.gov.cn':
            prefix=notice_parts.path.removesuffix('.shtml')+'/files/'
            if parts.netloc!='wjw.xinjiang.gov.cn' or not parts.path.startswith(prefix):raise ValueError('附件不属于该通知。')
        elif notice_parts.netloc=='sxwjw.shaanxi.gov.cn':
            section=section_of(parent);directory=notice_parts.path.rsplit('/',1)[0]+'/'
            if parts.netloc!='sxwjw.shaanxi.gov.cn' or not (parts.path.startswith(directory) or parts.path.rsplit('/',1)[0]+'/'==SX_SECTIONS[section]):raise ValueError('附件不属于该通知。')
        else:
            import re
            prefix=notice_parts.path.removesuffix('.shtml')+'/files/'
            legacy=re.fullmatch(r'/cms-search/downFiles/[a-f0-9]{32}\.pdf',parts.path)
            if parts.netloc!='www.nhc.gov.cn' or not (parts.path.startswith(prefix) or legacy):raise ValueError('附件不属于该通知。')
        if not title:raise ValueError('附件标题无效。')
        if url in known:continue
        known.add(url)
        if count>=MAX_PDFS:state['omitted']+=1;continue
        state['tasks'].append(dict(kind='PDF',url=url,title=title,status='Pending',attempts=0,error='',evidence='',notice=notice))
        count+=1

def final_status(state):
    if any(t['status']=='Pending' for t in state['tasks']):return 'Processing'
    return 'Partial' if state.get('source_incomplete') or state['omitted'] or any(t['status']=='Failed' for t in state['tasks']) else 'Completed'

def outcome(task,success,error='',evidence='',started=False):
    if not started:task['attempts']+=1
    if success:
        task.update(status='Done',error='',evidence=evidence)
    else:
        task.update(status='Failed' if task['attempts']>=MAX_ATTEMPTS else 'Pending',error=error,evidence='')
