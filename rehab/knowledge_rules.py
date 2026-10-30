"""Safe, versionable knowledge documents and bounded media/range handling."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
import json
import re
from urllib.parse import urlsplit

_operation = ContextVar('rehab_knowledge_operation', default=None)
ARTICLE = 'Rehab Knowledge Article'
MEDIA = 'Rehab Knowledge Media'
EVENT = 'Rehab Knowledge Event'
LINK = 'Rehab Knowledge Media Link'
RIGHTS = ('Original', 'Permission', 'Reference')
MIME = {'png': 'image/png', 'jpg': 'image/jpeg', 'webp': 'image/webp', 'mp4': 'video/mp4', 'webm': 'video/webm', 'pdf': 'application/pdf'}


@contextmanager
def knowledge_operation(action):
    token = _operation.set(action)
    try:
        yield
    finally:
        _operation.reset(token)


def operation():
    return _operation.get()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def text(value, label, maximum, required=True):
    if not isinstance(value, str) or len(value.strip()) > maximum or (required and not value.strip()) or '\x00' in value:
        raise ValueError(f'{label}无效。')
    return value.strip()


def boolean(value, label):
    if type(value) is not bool:
        raise ValueError(f'{label}须明确选择是或否。')
    return value


def confirmation(value,label):
    # Native form transport uses JSON boolean literals as strings.
    if isinstance(value,str) and value in ('true','false'):
        value=json.loads(value)
    return boolean(value,label)


def submit_batch_items(value):
    if isinstance(value,str):
        if len(value)>12000:raise ValueError('批量送审请求过长。')
        value=json.loads(value)
    if not isinstance(value,list) or not 1<=len(value)<=20:raise ValueError('请选择1至20份知识草稿。')
    seen=set();result=[]
    for item in value:
        if not isinstance(item,dict) or set(item)!={'name','modified'}:raise ValueError('草稿版本信息无效。')
        name=text(item['name'],'知识编号',140);modified=text(item['modified'],'草稿版本',80)
        if any(ord(c)<32 or ord(c)==127 for c in name+modified) or name in seen:raise ValueError('知识编号或版本无效，草稿不能重复选择。')
        seen.add(name);result.append(dict(name=name,modified=modified))
    return sorted(result,key=lambda item:item['name'])


def url(value):
    value = text(value, '来源链接', 2000)
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or any(c.isspace() for c in value):
        raise ValueError('来源须为无账号口令的 HTTPS 链接。')
    return value


def normalize(value):
    value = json.loads(value) if isinstance(value, str) else value
    keys = {'schema', 'title', 'audience', 'category', 'impairment', 'tags', 'summary', 'blocks', 'references', 'rights_basis', 'rights_note', 'public_access', 'review_due_on'}
    if not isinstance(value, dict) or set(value) != keys or value['schema'] != 'rehab-knowledge-v1':
        raise ValueError('知识内容结构无效。')
    result = {key: text(value[key], label, maximum, required) for key, label, maximum, required in (
        ('title','知识标题',200,True), ('category','资料分类',100,True), ('impairment','功能障碍分类',100,False),
        ('summary','摘要',1500,True), ('rights_note','内容权属及授权依据',2000,True))}
    if any('<' in result[key] or '>' in result[key] for key in ('title','category','impairment')):
        raise ValueError('标题和分类请使用纯文本；比较符号可使用 ≤ 或 ≥。')
    if value['audience'] not in ('Professional', 'Education') or value['rights_basis'] not in RIGHTS:
        raise ValueError('知识用途或权属方式无效。')
    result.update(schema=value['schema'], audience=value['audience'], rights_basis=value['rights_basis'], public_access=boolean(value['public_access'], '允许公开'))
    if result['public_access'] and result['audience'] != 'Education':
        raise ValueError('专业资料不能通过患者公开宣教页发布。')
    due = text(value['review_due_on'], '复审日期', 10)
    try:
        if date.fromisoformat(due).isoformat() != due:
            raise ValueError()
    except ValueError:
        raise ValueError('复审日期须为 YYYY-MM-DD。') from None
    result['review_due_on'] = due
    tags = value['tags']
    if not isinstance(tags, list) or len(tags) > 20:
        raise ValueError('最多设置 20 个标签。')
    result['tags'] = [text(t, '标签', 60) for t in tags]
    if len(set(result['tags'])) != len(tags):
        raise ValueError('标签不能重复。')
    blocks = value['blocks']
    if not isinstance(blocks, list) or not 1 <= len(blocks) <= 100:
        raise ValueError('正文须包含 1–100 个内容块。')
    result['blocks'] = []
    for b in blocks:
        if not isinstance(b, dict) or 'kind' not in b or 'key' not in b or not isinstance(b['key'], str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,39}', b['key']):
            raise ValueError('内容块标识无效。')
        row = {'key': b['key'], 'kind': b['kind']}
        if b['kind'] in ('Heading', 'Paragraph') and set(b) == {'key', 'kind', 'text'}:
            row['text'] = text(b['text'], '正文', 5000 if b['kind'] == 'Paragraph' else 200)
        elif b['kind'] == 'Bullets' and set(b) == {'key', 'kind', 'items'}:
            if not isinstance(b['items'], list) or not 1 <= len(b['items']) <= 30:
                raise ValueError('要点块须有 1–30 条内容。')
            row['items'] = [text(t, '要点', 1000) for t in b['items']]
        elif b['kind'] == 'Media' and set(b) == {'key', 'kind', 'media', 'caption'}:
            row.update(media=text(b['media'], '素材编号', 140), caption=text(b['caption'], '素材说明或替代文本', 1000))
        else:
            raise ValueError('内容块类型或字段无效；不接受任意 HTML、脚本或远程嵌入。')
        result['blocks'].append(row)
    if len({b['key'] for b in result['blocks']}) != len(blocks):
        raise ValueError('内容块标识不能重复。')
    if len(plain(result)) > 60000:
        raise ValueError('知识正文总长度超过 60000 字符。')
    refs = value['references']
    if not isinstance(refs, list) or len(refs) > 30:
        raise ValueError('最多填写 30 个来源。')
    result['references'] = []
    for ref in refs:
        if not isinstance(ref, dict) or set(ref) != {'title', 'url', 'note'}:
            raise ValueError('来源须包含标题、链接及使用范围说明。')
        result['references'].append({'title':text(ref['title'],'来源标题',300), 'url':url(ref['url']), 'note':text(ref['note'],'引用或使用范围',1000)})
    if result['rights_basis'] in ('Reference', 'Permission') and not refs:
        raise ValueError('引用或获授权内容须填写可核对来源。')
    return result


def plain(value):
    parts = [value['title'], value['summary'], value['category'], value['impairment'], *value['tags']]
    for b in value['blocks']:
        parts.extend(b.get('items', [])); parts.append(b.get('text', b.get('caption', '')))
    return '\n'.join(parts)


def media_names(value):
    return sorted({b['media'] for b in value['blocks'] if b['kind'] == 'Media'})


def byte_range(header, size):
    """One RFC byte range; unknown units/multiple/unsatisfiable ranges fail closed."""
    if not header:
        return 0, size - 1, False
    if not isinstance(header, str) or len(header) > 80 or not re.fullmatch(r'bytes=(\d*)-(\d*)', header):
        raise ValueError('无效字节范围。')
    first, last = header.removeprefix('bytes=').split('-')
    if not first and not last:
        raise ValueError('无效字节范围。')
    if not first:
        count = int(last)
        if count < 1:
            raise ValueError('无效字节范围。')
        return max(0, size - count), size - 1, True
    start, end = int(first), min(int(last), size - 1) if last else size - 1
    if start >= size or end < start:
        raise ValueError('无效字节范围。')
    return start, end, True
