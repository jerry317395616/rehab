"""Bounded, content-exact import of independently reviewed knowledge drafts."""
import json
from rehab.knowledge_rules import normalize

MAX_BYTES=512*1024
MAX_ARTICLES=20


def batch(value):
    if isinstance(value,str):
        if len(value.encode('utf-8'))>MAX_BYTES:raise ValueError('导入内容超过512 KiB。')
        try:value=json.loads(value)
        except (ValueError,TypeError):raise ValueError('导入内容须为有效的JSON数组。') from None
    else:
        try:encoded=json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf-8')
        except (TypeError,ValueError):raise ValueError('导入内容无法编码。') from None
        if len(encoded)>MAX_BYTES:raise ValueError('导入内容超过512 KiB。')
    if not isinstance(value,list) or not 1<=len(value)<=MAX_ARTICLES:raise ValueError('每批须提供1至20份知识草稿。')
    result=[];seen=set()
    for raw in value:
        item=normalize(raw)
        if any(block['kind']=='Media' for block in item['blocks']):raise ValueError('批量草稿暂不接受素材引用，请在建立后逐篇上传。')
        key=(item['audience'],item['title'].casefold())
        if key in seen:raise ValueError('同一用途的标题不能在本批中重复。')
        seen.add(key);result.append(item)
    return result
