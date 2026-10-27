"""Deterministic bounded public-source comparison, never a clinical conclusion."""
from rehab.quality_notice_rules import notice_url, safe_title
PAGES=(1,2,3)
SCHEMA='rehab-quality-watch-v1'
MAX_NOTICES=300

def consolidate(pages):
    found={}
    for page,rows in pages:
        if page not in PAGES or not isinstance(rows,list) or len(rows)>100:raise ValueError('公开栏目页面范围无效。')
        for row in rows:
            if not isinstance(row,dict) or set(row)!={'title','url'}:raise ValueError('候选格式无效。')
            url=notice_url(row['url']);title=safe_title(row['title'])
            if not title:raise ValueError('通知标题无效。')
            previous=found.get(url)
            if previous and previous['title']!=title:raise ValueError('同一通知在不同页面标题不一致。')
            if not previous:found[url]=dict(url=url,title=title,page=page)
    if len(found)>MAX_NOTICES:raise ValueError('候选范围过大。')
    return sorted(found.values(),key=lambda row:(row['page'],row['url']))

def compare(old,current):
    if old is None:return None
    before={row['url']:row for row in old};after={row['url']:row for row in current}
    return dict(added=[after[k] for k in sorted(after.keys()-before.keys())],
                retitled=[dict(url=k,title=after[k]['title'],previous_title=before[k]['title'],page=after[k]['page']) for k in sorted(after.keys() & before.keys()) if after[k]['title']!=before[k]['title']],
                outside=[before[k] for k in sorted(before.keys()-after.keys())])
