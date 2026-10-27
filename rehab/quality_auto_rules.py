"""Bounded task list for unreviewed public PDF extraction."""
from rehab.quality_notice_rules import notice_url, safe_title
from rehab.quality_discovery_rules import source_url
from urllib.parse import urlsplit
SCHEMA='rehab-quality-auto-v1'
MAX_NOTICES=300
MAX_PDFS=200
MAX_ATTEMPTS=3

def initial(notices):
    if not isinstance(notices,list) or len(notices)>MAX_NOTICES:raise ValueError('观察通知范围过大。')
    tasks=[];seen=set()
    for row in notices:
        url=notice_url(row['url']);title=safe_title(row['title'])
        if not title or url in seen:raise ValueError('观察通知不完整或重复。')
        seen.add(url);tasks.append(dict(kind='Notice',url=url,title=title,status='Pending',attempts=0,error='',evidence=''))
    return dict(schema=SCHEMA,tasks=tasks,omitted=0)

def add_attachments(state,notice,rows):
    if not isinstance(rows,list) or len(rows)>50:raise ValueError('附件列表超过范围。')
    count=sum(t['kind']=='PDF' for t in state['tasks']);known={t['url'] for t in state['tasks'] if t['kind']=='PDF'}
    for row in rows:
        url=source_url(row['url']);title=safe_title(row['title'])
        prefix=urlsplit(notice_url(notice)).path.removesuffix('.shtml')+'/files/'
        if urlsplit(url).netloc!='wjw.xinjiang.gov.cn' or not urlsplit(url).path.startswith(prefix):raise ValueError('附件不属于该通知。')
        if not title:raise ValueError('附件标题无效。')
        if url in known:continue
        known.add(url)
        if count>=MAX_PDFS:state['omitted']+=1;continue
        state['tasks'].append(dict(kind='PDF',url=url,title=title,status='Pending',attempts=0,error='',evidence='',notice=notice))
        count+=1

def final_status(state):
    if any(t['status']=='Pending' for t in state['tasks']):return 'Processing'
    return 'Partial' if state['omitted'] or any(t['status']=='Failed' for t in state['tasks']) else 'Completed'

def outcome(task,success,error='',evidence='',started=False):
    if not started:task['attempts']+=1
    if success:
        task.update(status='Done',error='',evidence=evidence)
    else:
        task.update(status='Failed' if task['attempts']>=MAX_ATTEMPTS else 'Pending',error=error,evidence='')
