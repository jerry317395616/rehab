"""Pure integrity rules for frozen knowledge and explicit publication facts."""
from datetime import date
import re
from rehab.assessment_rules import digest
from rehab.knowledge_rules import ARTICLE,MEDIA,canonical,normalize,plain,media_names


def event_references(action,reason):
    """Explicit identities copied into server-authored knowledge event text."""
    if action in ('created','edited','assign_editor','submit','return','publish','withdraw','discard'):return []
    patterns={'media_uploaded':(MEDIA,r'上传私有素材 ([A-Za-z0-9_-]{1,140})'),
              'superseded':(ARTICLE,r'新版本 ([A-Za-z0-9_-]{1,140}) 经临床审核发布')}
    if action not in patterns or not isinstance(reason,str):raise ValueError('知识历史来源无法核定。')
    doctype,pattern=patterns[action];match=re.fullmatch(pattern,reason)
    if not match:raise ValueError('知识历史来源无法核定。')
    return [(doctype,match.group(1))]


def verified_content(raw,content_digest,search_text,indexed,links):
    value=normalize(raw)
    if not isinstance(raw,str) or canonical(value)!=raw or digest(value)!=content_digest or plain(value)!=search_text:
        raise ValueError('知识正文或检索摘要已变化，不能沿用原审核。')
    for key in ('title','audience','category','impairment','public_access','review_due_on'):
        actual=bool(indexed.get(key)) if key=='public_access' else str(indexed.get(key) or '')
        expected=value[key] if key=='public_access' else str(value[key] or '')
        if actual!=expected:raise ValueError('知识索引与正文不一致。')
    if sorted(row['media'] for row in links)!=media_names(value) or any(not re.fullmatch('[a-f0-9]{64}',str(row.get('sha256',''))) for row in links):
        raise ValueError('知识正文与素材引用不一致。')
    return value


def valid_publication(header,on):
    try:due=date.fromisoformat(str(header.get('review_due_on')));current=date.fromisoformat(str(on))
    except (ValueError,TypeError):return False
    actor=header.get('reviewed_by');note=header.get('review_note')
    return bool(header.get('status')=='Published' and due>=current and actor
        and actor not in (header.get('created_by'),header.get('last_edited_by'),header.get('draft_editor'))
        and header.get('reviewed_at') and isinstance(note,str) and note.strip() and header.get('published_at')
        and header.get('company') and header.get('family')
        and header.get('active_key')==digest([header.get('company'),header.get('family')]))
